// Joining a room never costs newer work. That someone is in a room says only
// that the room is in use, not that it is newer than a saved workflow: a team
// member is asked then. An empty room with someone in it is not filled over
// them. And the room's save stamp follows every confirmed save, so that a
// session people are working in is joined without a question.

import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { attachAwareness } from '../collab/awarenessStore';
import {
  decideFirstSync, type FirstSyncFacts, type FirstSyncOutcome, type RoomAnswer, type RoomQuestion,
} from '../collab/firstSync';
import type { RoomDocs } from '../collab/roomDocs';
import { EMPTY_ROOM_WAIT_MS, FILL_SETTLE_MS, RoomSync } from '../collab/roomSync';
import type { CollabRoomState } from '../collab/useCollab';
import { docContentId, readRoomStamp, roomContentId, workflowToDoc, writeRoomStamp } from '../collab/yjsDoc';
import { CloudSaveQueue, LIVE_ROOM_WINS } from '../features/workflow/cloudSaveQueue';
import { workflowDocuments } from '../features/workflow/documents';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabRequestsAtom, collabRoom, collabSessionAtom, collabUnansweredAtom, dismissCollab, IDLE_COLLAB_SESSION,
} from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';
import type { Workflow } from '../types';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import {
  arrived, node, roomAnswers, roomHost, roomNodes, roomOf, syncFrom, syncTo, tabNodes, workflow, type TabRef,
} from './helpers/roomHost';
import '../i18n';

// The hosted editor's rooms, except where a case is about the app's own backend.
const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'cloud' as 'local' | 'cloud', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/config', () => transport);

// The room's connection, driven by the test: what useCollab reports. Like the
// real one it hands out the document the session keeps for a workflow.
const connection = vi.hoisted(() => {
  const closed = {
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  };
  return { closed, state: closed as unknown, listeners: new Set<() => void>(), docs: null as unknown };
});
function report(next: Partial<CollabRoomState>) {
  connection.state = { ...(connection.state as CollabRoomState), ...next };
  connection.listeners.forEach(listener => listener());
}
vi.mock('../collab/useCollab', () => ({
  useCollab: (_workflowId: string | null, _user: unknown, docs: unknown) => {
    connection.docs = docs;
    return useSyncExternalStore(
      listener => { connection.listeners.add(listener); return () => { connection.listeners.delete(listener); }; },
      () => connection.state,
    );
  },
}));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
// Who the app's own backend says is in its rooms.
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

/** Whoever is in the empty room has had their time to fill it (fake timers). */
const nobodyFillsIt = () => act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_ROOM_WAIT_MS); });

/** A node as a room stores it. */
const stored = (id: string) => ({ id, type: 'fastqc', position: [0, 0], params: {} });

describe('the decision at first sync: presence alone does not make a room the newer side', () => {
  const rows: Array<[string, Partial<FirstSyncFacts>, FirstSyncOutcome]> = [
    ['member: a room without a stamp with someone in it: the person is asked', { others: 1 }, 'askSession'],
    ['member: the same with unsaved edits in the tab', { others: 1, tabChanged: true }, 'askSession'],
    ['member: unsaved room edits on an older revision, others in the room: the person is asked',
      { stamp: { revision: R1, content: 'other' }, others: 2 }, 'askSession'],
    ['member: the same with unsaved edits in the tab',
      { stamp: { revision: R1, content: 'other' }, others: 2, tabChanged: true }, 'askSession'],
    ['member: an empty tab still takes a room without a stamp that someone is in', { others: 1, tabBlank: true }, 'adopt'],
    ['member: a room stamped at the row\'s revision is taken, with someone in it',
      { stamp: { revision: R2, content: 'other' }, others: 1 }, 'adopt'],
    ['member: a room stamped at a later revision is taken, with someone in it',
      { stamp: { revision: R3, content: 'other' }, others: 1 }, 'adopt'],
    ['member: a room stamped at the row\'s revision and a tab with unsaved edits are merged',
      { stamp: { revision: R2, content: 'other' }, others: 1, tabChanged: true }, 'merge'],
    ['member: a room stamped at a later revision and a tab with unsaved edits are merged',
      { stamp: { revision: R3, content: 'other' }, others: 1, tabChanged: true }, 'merge'],
    ['member: a room that is exactly an older saved revision takes the tab, whoever is in it',
      { stamp: { revision: R1, content: 'room' }, others: 1 }, 'push'],
  ];
  it.each(rows)('%s', (_name, over, outcome) => {
    expect(decideFirstSync(facts(over))).toBe(outcome);
  });
});

describe('the decision at first sync: an empty room', () => {
  const empty = { roomEmpty: true, waited: true };
  const justOpened = { roomEmpty: true, waited: false };
  const rows: Array<[string, Partial<FirstSyncFacts>, FirstSyncOutcome]> = [
    ['nobody else, member, no stamp: the room takes the tab', { ...empty }, 'push'],
    ['nobody else, member, a stamp older than the row: the room takes the tab',
      { ...empty, stamp: { revision: R1, content: 'emptied' } }, 'push'],
    ['nobody else, host: the room takes the tab', { ...empty, role: 'localHost', tabChanged: true, hasBase: false }, 'push'],
    ['nobody else, guest of a cloud room: the room takes the tab', { ...empty, role: 'cloudGuest' }, 'push'],
    ['nobody else, guest on the app\'s backend: the room takes the tab', { ...empty, role: 'localGuest', tabChanged: true }, 'push'],
    ['an empty tab has nothing to exchange, whoever is there', { ...empty, tabBlank: true, others: 1 }, 'bind'],
    ['a viewer writes nothing, whoever is there', { ...empty, canWrite: false, others: 1 }, 'bind'],
    ['member, stamped at the row\'s revision: the emptied room is the newer side',
      { ...empty, stamp: { revision: R2, content: 'emptied' } }, 'adopt'],
    ['member, stamped at a later revision, others in it: the emptied room is the newer side',
      { ...empty, stamp: { revision: R3, content: 'emptied' }, others: 2 }, 'adopt'],
    ['member, stamped at a later revision, unsaved edits in the tab: they are applied onto the room',
      { ...empty, stamp: { revision: R3, content: 'emptied' }, others: 1, tabChanged: true }, 'merge'],
    ['someone else there, member: they get time to fill it first', { ...justOpened, others: 1 }, 'wait'],
    ['someone else there, host: they get time to fill it first',
      { ...justOpened, role: 'localHost', others: 1, tabChanged: true, hasBase: false }, 'wait'],
    ['someone else there, guest of a cloud room: they get time to fill it first', { ...justOpened, role: 'cloudGuest', others: 1 }, 'wait'],
    ['someone else there, guest on the app\'s backend: they get time to fill it first',
      { ...justOpened, role: 'localGuest', others: 1 }, 'wait'],
    ['someone else there, member, no stamp: the person is asked', { ...empty, others: 1 }, 'askSession'],
    ['someone else there, member, a stamp older than the row: the person is asked',
      { ...empty, others: 1, stamp: { revision: R1, content: 'emptied' } }, 'askSession'],
    ['someone else there, host: the person is asked',
      { ...empty, role: 'localHost', others: 1, tabChanged: true, hasBase: false }, 'askSession'],
    ['someone else there, guest of a cloud room with nothing of their own: the tab takes the room',
      { ...empty, role: 'cloudGuest', others: 1 }, 'adopt'],
    ['someone else there, guest on the app\'s backend with nothing of their own: the tab takes the room',
      { ...empty, role: 'localGuest', others: 1 }, 'adopt'],
    ['someone else there, guest of a cloud room who changed the tab: the person is asked',
      { ...empty, role: 'cloudGuest', others: 1, tabChanged: true }, 'askSession'],
    ['someone else there, guest on the app\'s backend who changed the tab: the person is asked',
      { ...empty, role: 'localGuest', others: 1, tabChanged: true }, 'askSession'],
  ];
  it.each(rows)('%s', (_name, over, outcome) => {
    expect(decideFirstSync(facts(over))).toBe(outcome);
  });
});

// ---------------------------------------------------------------------------
// The hosted editor's tabs with their save queue, and the collaboration unit.

const store = getDefaultStore();
const cloudEditor = {
  editorMode: true, user: { id: 'user-a', name: 'A', email: 'a@example.test' },
  team: { id: 'team-a', name: 'A' }, accountUrl: null, clerkPublishableKey: null, oauth: null,
} as unknown as CloudConfig;

/**
 * The hosted editor with one team workflow open, and the website's row of it:
 * a save that names a revision the row is no longer at is refused.
 * `saves.hold()` keeps the website's answer to every save from then on back
 * (the row has it, the editor has not heard) until `saves.release()`.
 * `saves.failAfterRefusal()`: once the next save was refused, every save
 * fails before it reaches the row, until `saves.mend()`.
 * `savedElsewhere(workflow)`: someone else saves the row, which this editor
 * does not hear of; it hands back the row's new revision.
 */
async function openCloudEditor(row: Workflow, revision: string) {
  const real = await vi.importActual<typeof import('../api/website')>('../api/website');
  let clock = Date.parse(revision);
  let storedRow = {
    id: row.id!, name: row.name, description: null as string | null,
    definition: JSON.parse(JSON.stringify(real.workflowDefinition(row))) as Record<string, unknown>, updatedAt: revision,
  };
  const puts: Array<{ status: number; nodes: string[] }> = [];
  let holding = false;
  let waiting: Array<() => void> = [];
  let failing: 'no' | 'afterRefusal' | 'yes' = 'no';
  const saves = {
    failAfterRefusal: () => { failing = 'afterRefusal'; },
    mend: () => { failing = 'no'; },
    hold: () => { holding = true; },
    /** Lets the answers that wait through; later saves are held again. */
    release: () => {
      const answers = waiting;
      waiting = [];
      answers.forEach(answer => answer());
    },
    open: () => { holding = false; saves.release(); },
  };
  website.listCloudWorkflows.mockImplementation(async () => [{ id: storedRow.id, name: storedRow.name, description: null }]);
  website.getCloudWorkflow.mockImplementation(async () => real.rowToWorkflow(structuredClone(storedRow)));
  website.createCloudWorkflow.mockImplementation(async (name: string, options: { workflow: Workflow }) => real.rowToWorkflow({
    id: 'copy-1', name, description: null, updatedAt: new Date(clock += 1000).toISOString(),
    definition: JSON.parse(JSON.stringify(real.workflowDefinition(options.workflow))) as Record<string, unknown>,
  }));
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow, context?: { expectedUpdatedAt?: string }) => {
    const nodes = wf.nodes.map(item => item.id).sort();
    if (failing === 'yes') {
      puts.push({ status: 502, nodes });
      throw new real.WebsiteApiError('Bad gateway', 502);
    }
    if (context?.expectedUpdatedAt !== undefined && Date.parse(context.expectedUpdatedAt) !== Date.parse(storedRow.updatedAt)) {
      puts.push({ status: 409, nodes });
      if (failing === 'afterRefusal') failing = 'yes';
      throw new real.WebsiteApiError('Workflow changed since it was opened.', 409);
    }
    clock += 1000;
    storedRow = {
      ...storedRow, name: wf.name, definition: JSON.parse(JSON.stringify(real.workflowDefinition(wf))) as Record<string, unknown>,
      updatedAt: new Date(clock).toISOString(),
    };
    puts.push({ status: 200, nodes });
    const answer = structuredClone(storedRow);
    if (holding) await new Promise<void>(resolve => { waiting.push(resolve); });
    return answer;
  });
  writeOpenWorkflows([row.id!], 'user-a.team-a', row.id!);
  store.set(cloudConfigAtom, cloudEditor);
  const api: { current: Editor | null } = { current: null };
  const view = render(<EditorWithRoom api={api} />);
  await waitFor(() => expect(api.current?.cloudRestored).toBe(true));
  await waitFor(() => expect(api.current?.activeWorkflow.id).toBe(row.id));
  const savedElsewhere = (wf: Workflow): string => {
    clock += 1000;
    storedRow = {
      ...storedRow, name: wf.name, definition: JSON.parse(JSON.stringify(real.workflowDefinition(wf))) as Record<string, unknown>,
      updatedAt: new Date(clock).toISOString(),
    };
    return storedRow.updatedAt;
  };
  /** The ids of the nodes the row holds. */
  const rowNodes = () => (storedRow.definition as { nodes: Array<{ id: string }> }).nodes.map(item => item.id).sort();
  return { api: api as { current: Editor }, view, puts, row: () => storedRow, rowNodes, saves, savedElsewhere };
}

let leaveRoom: (() => void) | null = null;

/**
 * The connection to the room of the workflow on screen opens. `guest`: a
 * share-link guest is in it already; the cloud room sends who is there before
 * its content.
 */
function connectRoom(id: string, guest = false): Y.Doc {
  const docs = connection.docs as RoomDocs;
  const doc = docs.entry(id, () => new Y.Doc()).doc;
  if (guest) {
    const awareness = new Awareness(doc);
    leaveRoom = attachAwareness(awareness, { id: 'user-a', name: 'A', color: '#123456', sessionId: 'session-me' });
    const remote = new Awareness(new Y.Doc());
    remote.setLocalState({ user: { id: 'guest-1', name: 'Guest', color: '#abcdef', sessionId: 'session-g' }, cursor: null, selection: { nodeIds: [] } });
    applyAwarenessUpdate(awareness, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote');
  }
  act(() => report({ room: { doc, workflowId: id }, connected: true }));
  return doc;
}

/** The room's content arrives over that connection, as the Worker kept it. */
function roomArrives(server: Y.Doc, doc: Y.Doc) {
  syncFrom(server, doc);
  act(() => report({ synced: true }));
}

function openRoom(id: string, server: Y.Doc, guest = false): Y.Doc {
  const doc = connectRoom(id, guest);
  roomArrives(server, doc);
  return doc;
}

async function settle(milliseconds = 3000) {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, milliseconds)); });
}

function cloudSetup() {
  vi.clearAllMocks();
  localStorage.clear();
  workflowDocuments.reset();
  dismissAllNotifications();
  connection.state = connection.closed;
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, { id: 'user-a', name: 'A', color: '#123456' });
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
}
function cloudTeardown() {
  leaveRoom?.();
  leaveRoom = null;
  act(() => dismissCollab());
  store.set(cloudConfigAtom, null);
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
}

// Monday: a session left the room holding a(x=1) and z.
const monday = workflow('saved-a', 'Team workflow', [node('a', { x: 1 }), node('z')]);
// Since then, without a session: a changed, z deleted, b and c added; saved as revision R2.
const tuesday = workflow('saved-a', 'Team workflow', [node('a', { x: 2 }), node('b'), node('c')]);
const TUESDAY = [['a', { x: 2 }], ['b', {}], ['c', {}]];

describe('a team member whose saved workflow is newer joins a room only a share-link guest is in', () => {
  beforeEach(cloudSetup);
  afterEach(cloudTeardown);

  /** The room: Monday's content without a stamp, or stamped at an older revision and edited since without a save. */
  function staleRoom(stamped: boolean): Y.Doc {
    const server = roomOf(monday, stamped ? { revision: R1 } : undefined);
    if (stamped) server.getMap('nodes').set('late', stored('late'));
    return server;
  }
  const staleNodes = (stamped: boolean) => (stamped ? [['a', { x: 1 }], ['late', {}], ['z', {}]] : [['a', { x: 1 }], ['z', {}]]);

  it.each([
    ['has no stamp', false],
    ['is stamped at an older revision and was edited since', true],
  ])('is asked, and until the answer the tab, the row and the room stay as they are (the room %s)', async (_case, stamped) => {
    const { api, view, puts, row } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', staleRoom(stamped), true);
    await settle(4000);

    const dialogs = getDialogSnapshot();
    expect(dialogs).toHaveLength(1);
    expect(dialogs[0].title).toBe('Two versions of this workflow');
    // The question for a room that may be in use: no "Keep both", which belongs to a room nobody is in.
    expect(dialogs[0].choices?.map(choice => choice.label)).toEqual(['Keep mine', 'Use the session\'s version']);
    expect(tabNodes(api.current.activeWorkflow)).toEqual(TUESDAY);
    expect(puts).toEqual([]);
    expect(row().updatedAt).toBe(R2);
    expect(roomNodes(doc)).toEqual(staleNodes(stamped));
    view.unmount();
  }, 30000);

  it('"Keep mine" puts the tab into the room and saves nothing', async () => {
    const { api, view, puts, row } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', staleRoom(false), true);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    act(() => resolveDialog(getDialogSnapshot()[0].id, 'mine'));
    await waitFor(() => expect(roomNodes(doc)).toEqual(TUESDAY));
    await settle();

    expect(tabNodes(api.current.activeWorkflow)).toEqual(TUESDAY);
    expect(puts).toEqual([]);
    expect(row().updatedAt).toBe(R2);
    // The room holds the saved revision now, and says so.
    expect(readRoomStamp(doc)).toEqual({ revision: R2, content: roomContentId(tuesday) });
    view.unmount();
  }, 30000);

  it('"Use the session\'s version" puts the room into the tab without an undo step and keeps the person\'s version in a tab of its own', async () => {
    const { api, view } = await openCloudEditor(tuesday, R2);
    openRoom('saved-a', staleRoom(false), true);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    act(() => resolveDialog(getDialogSnapshot()[0].id, 'theirs'));

    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual(staleNodes(false)));
    expect(api.current.activeWorkflow.id).toBe('saved-a');
    expect(api.current.workflows).toHaveLength(2);
    expect(api.current.workflows[1].name).toBe('Team workflow (my copy)');
    expect(tabNodes(api.current.workflows[1])).toEqual(TUESDAY);

    expect(api.current.history.canUndo()).toBe(false);
    act(() => api.current.history.undo());
    expect(tabNodes(api.current.activeWorkflow)).toEqual(staleNodes(false));
    view.unmount();
  }, 30000);

  it.each([
    ['while the question is open', true],
    ['after the question was closed without an answer', false],
  ])('meets a save made from the room %s as a change from elsewhere: the person\'s next save is refused and replaces nothing', async (_case, whileOpen) => {
    const { api, view, puts, row, rowNodes, savedElsewhere } = await openCloudEditor(tuesday, R2);
    openRoom('saved-a', staleRoom(false), true);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    await settle(500);
    // Someone in the room saves what the room holds, with one more node.
    const roomWork = workflow('saved-a', 'Team workflow', [...monday.nodes, node('roomwork')]);
    let saved = whileOpen ? savedElsewhere(roomWork) : '';
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    await settle(500);
    if (!whileOpen) saved = savedElsewhere(roomWork);

    // The person goes on beside the room and edits.
    act(() => {
      api.current.updateWorkflow(api.current.activeIndex, { nodes: [...api.current.activeWorkflow.nodes, node('mine')] });
    });
    await waitFor(() => expect(workflowDocuments.isConflicted('saved-a')).toBe(true), { timeout: 5000 });
    await settle(1000);

    expect(puts).toEqual([{ status: 409, nodes: ['a', 'b', 'c', 'mine'] }]);
    expect(row().updatedAt).toBe(saved);
    expect(rowNodes()).toEqual(['a', 'roomwork', 'z']);
    expect(tabNodes(api.current.activeWorkflow)).toEqual([...TUESDAY, ['mine', {}]]);
    view.unmount();
  }, 30000);

  it('replaces nothing in a row that someone saved before the person joined and put the question off: the next save is a conflict', async () => {
    const { api, view, puts, row, rowNodes, savedElsewhere } = await openCloudEditor(tuesday, R2);
    // The tab does not know of this save, and never holds what the room holds.
    const saved = savedElsewhere(workflow('saved-a', 'Team workflow', [node('a', { x: 1 }), node('z'), node('elsewhere')]));
    openRoom('saved-a', staleRoom(false), true);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    await settle(500);
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    await settle(500);

    act(() => {
      api.current.updateWorkflow(api.current.activeIndex, { nodes: [...api.current.activeWorkflow.nodes, node('mine')] });
    });
    await waitFor(() => expect(puts).not.toHaveLength(0), { timeout: 5000 });
    await settle(1000);

    expect(puts).toEqual([{ status: 409, nodes: ['a', 'b', 'c', 'mine'] }]);
    expect(workflowDocuments.isConflicted('saved-a')).toBe(true);
    expect(row().updatedAt).toBe(saved);
    expect(rowNodes()).toEqual(['a', 'elsewhere', 'z']);
    view.unmount();
  }, 30000);

  it.each([
    ['at the row\'s revision', false],
    ['at a revision the session saved since', true],
  ])('goes on in the room with unsaved edits, and saves them without a conflict (the room %s)', async (_case, savedSince) => {
    const { api, view, puts, rowNodes, savedElsewhere } = await openCloudEditor(tuesday, R2);
    const session = workflow('saved-a', 'Team workflow', [...tuesday.nodes, node('session')]);
    const revision = savedSince ? savedElsewhere(session) : R2;
    act(() => {
      api.current.updateWorkflow(api.current.activeIndex, { nodes: [...api.current.activeWorkflow.nodes, node('mine')] });
    });
    const server = roomOf(savedSince ? session : tuesday, { revision });
    if (!savedSince) server.getMap('nodes').set('session', stored('session'));
    openRoom('saved-a', server, true);
    const both = [...TUESDAY, ['mine', {}], ['session', {}]];
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual(both));
    await waitFor(() => expect(puts.at(-1)?.status).toBe(200), { timeout: 5000 });
    await settle(1000);

    expect(getDialogSnapshot()).toEqual([]);
    expect(workflowDocuments.isConflicted('saved-a')).toBe(false);
    expect(rowNodes()).toEqual(['a', 'b', 'c', 'mine', 'session']);
    // The save of what the tab took is in the room's stream from here on.
    expect(workflowDocuments.shared()).toBe('saved-a');
    view.unmount();
  }, 30000);

  it('is in the room it joined again without a question, also once the question of the session before is closed', async () => {
    const { api, view, puts, rowNodes, savedElsewhere } = await openCloudEditor(tuesday, R2);
    openRoom('saved-a', staleRoom(false), true);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    // The session ends while its question is on screen.
    act(() => {
      store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION });
      report(connection.closed);
    });
    expect(store.get(collabUnansweredAtom)).toEqual([]);

    // The person joins again: the room is at the row's revision by now, so the tab is bound to it.
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    openRoom('saved-a', roomOf(tuesday, { revision: R2 }), true);
    expect((connection.docs as RoomDocs).get('saved-a')?.sync?.bound).toBe(true);
    expect(getDialogSnapshot()).toHaveLength(1);
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(store.get(collabUnansweredAtom)).toEqual([]);
    expect(workflowDocuments.shared()).toBe('saved-a');

    // So a save of someone in the room, which their tab stamps the room with, is not a conflict for this tab.
    workflowDocuments.noteRoomStamp('saved-a', savedElsewhere(workflow('saved-a', 'Team workflow', [...tuesday.nodes, node('colleague')])));
    const edited = [...api.current.activeWorkflow.nodes, node('mine')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: edited });
    });
    await waitFor(() => expect(puts.map(put => put.status)).toEqual([409, 200]), { timeout: 5000 });
    expect(workflowDocuments.isConflicted('saved-a')).toBe(false);
    expect(rowNodes()).toEqual(['a', 'b', 'c', 'mine']);
    view.unmount();
  }, 30000);

  it('takes a room stamped at the row\'s revision and edited since without a question, as before', async () => {
    const { api, view } = await openCloudEditor(tuesday, R2);
    const server = roomOf(tuesday, { revision: R2 });
    server.getMap('nodes').set('late', stored('late'));
    openRoom('saved-a', server, true);

    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([...TUESDAY, ['late', {}]]));
    expect(getDialogSnapshot()).toEqual([]);
    view.unmount();
  }, 30000);

  it('a share-link guest alone in the stale room takes it and writes nothing into it, as before', () => {
    const tab: TabRef = { current: { ...tuesday } };
    const doc = arrived(staleRoom(false));
    const written = vi.fn();
    doc.on('update', written);
    const sync = new RoomSync(doc, 'saved-a', roomHost(tab, { role: () => 'cloudGuest', openedWith: () => ({ ...tuesday }) }));
    sync.start(true);

    expect(sync.bound).toBe(true);
    expect(tabNodes(tab.current)).toEqual(staleNodes(false));
    expect(written).not.toHaveBeenCalled();
    sync.stop();
  });
});

describe('a save that is refused while the room\'s content is on its way', () => {
  beforeEach(cloudSetup);
  afterEach(cloudTeardown);

  const session = workflow('saved-a', 'Team workflow', [...tuesday.nodes, node('session')]);
  const notice = () => getNotificationsSnapshot().some(toast => toast.id === 'cloud-save-saved-a');

  /** A member has an unsaved node; the session has saved the workflow since, and its room is connected. */
  async function joinWithUnsavedWork(someoneThere: boolean) {
    const editor = await openCloudEditor(tuesday, R2);
    const revision = editor.savedElsewhere(session);
    act(() => {
      editor.api.current.updateWorkflow(editor.api.current.activeIndex, { nodes: [...editor.api.current.activeWorkflow.nodes, node('mine')] });
    });
    return { ...editor, server: roomOf(session, { revision }), doc: connectRoom('saved-a', someoneThere) };
  }
  const refused = { status: 409, nodes: ['a', 'b', 'c', 'mine'] };
  const both = ['a', 'b', 'c', 'mine', 'session'];

  it.each([
    ['with someone else in the room', true],
    ['alone in the room', false],
  ])('leaves no conflict once the tab holds what the session saved: both versions are saved (%s)', async (_case, someoneThere) => {
    const { api, view, puts, rowNodes, server, doc } = await joinWithUnsavedWork(someoneThere);
    await settle(3000);
    expect(puts).toEqual([refused]);
    expect(workflowDocuments.isConflicted('saved-a')).toBe(true);
    expect(notice()).toBe(true);

    roomArrives(server, doc);
    await waitFor(() => expect(puts).toHaveLength(2), { timeout: 5000 });
    await settle(1000);
    expect(puts).toEqual([refused, { status: 200, nodes: both }]);
    expect(rowNodes()).toEqual(both);
    expect(tabNodes(api.current.activeWorkflow).map(([id]) => id)).toEqual(both);
    expect(workflowDocuments.isConflicted('saved-a')).toBe(false);
    expect(workflowDocuments.saveStatus('saved-a')).toBe('saved');
    expect(notice()).toBe(false);
    expect(getDialogSnapshot()).toEqual([]);
    view.unmount();
  }, 30000);

  it('stays a conflict when someone outside the room has saved since: the row is not written', async () => {
    const { api, view, puts, row, rowNodes, savedElsewhere, server, doc } = await joinWithUnsavedWork(true);
    const outside = savedElsewhere(workflow('saved-a', 'Team workflow', [...tuesday.nodes, node('outside')]));
    await settle(3000);
    expect(puts).toEqual([refused]);

    roomArrives(server, doc);
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow).map(([id]) => id)).toEqual(both));
    await settle(3000);
    expect(puts).toEqual([refused]);
    expect(row().updatedAt).toBe(outside);
    expect(rowNodes()).toEqual(['a', 'b', 'c', 'outside']);
    expect(workflowDocuments.isConflicted('saved-a')).toBe(true);
    expect(notice()).toBe(true);
    view.unmount();
  }, 30000);

  it('does not come about when the content comes at once: the save goes on from the session\'s, also alone in the room', async () => {
    const { view, puts, rowNodes, server, doc } = await joinWithUnsavedWork(false);
    roomArrives(server, doc);
    await waitFor(() => expect(puts).toHaveLength(2), { timeout: 5000 });
    await settle(1000);
    expect(puts).toEqual([{ status: 409, nodes: both }, { status: 200, nodes: both }]);
    expect(rowNodes()).toEqual(both);
    expect(workflowDocuments.isConflicted('saved-a')).toBe(false);
    view.unmount();
  }, 30000);
});

describe('the save stamp of a room a team member works in', () => {
  beforeEach(cloudSetup);
  afterEach(cloudTeardown);

  it('follows a confirmed save also when the room has moved on meanwhile, so the next member joins without a question', async () => {
    const { api, view, puts, row, saves } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', new Y.Doc());
    expect(readRoomStamp(doc)).toEqual({ revision: R2, content: roomContentId(tuesday) });

    // An own edit; the website's answer to its save is on its way.
    saves.hold();
    const edited = [...api.current.activeWorkflow.nodes, node('d')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: edited });
    });
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 5000 });
    const saved = api.current.activeWorkflow;
    const revision = row().updatedAt;
    // Meanwhile a collaborator's node reaches the room.
    act(() => { doc.transact(() => doc.getMap('nodes').set('theirs', stored('theirs')), 'remote'); });
    expect(readRoomStamp(doc)?.revision).toBe(R2);

    await act(async () => { saves.release(); });
    await waitFor(() => expect(readRoomStamp(doc)?.revision).toBe(revision));
    // The stamp names what was saved, not what the room holds by now.
    expect(readRoomStamp(doc)?.content).toBe(roomContentId(saved));
    expect(readRoomStamp(doc)?.content).not.toBe(docContentId(doc, api.current.activeWorkflow));

    // A second member, whose clean tab is the row at that revision, joins while the first is in the room.
    const second: TabRef = { current: { ...saved } };
    const asked: RoomQuestion[] = [];
    const beforeReplace = vi.fn();
    const sync = new RoomSync(arrived(doc), 'saved-a', roomHost(second, {
      role: () => 'cloudMember',
      countOthers: () => 1,
      savedBase: () => ({ content: saved, revision, dirty: false }),
      ask: async question => { asked.push(question); return null; },
      beforeReplace,
    }));
    sync.start(true);
    expect(asked).toEqual([]);
    expect(sync.bound).toBe(true);
    expect(tabNodes(second.current)).toEqual([...TUESDAY, ['d', {}], ['theirs', {}]]);
    expect(beforeReplace).not.toHaveBeenCalled();
    sync.stop();
    saves.open();
    view.unmount();
  }, 30000);

  it('is not written for the revision a tab had before it took the room: the room is not that revision plus later edits', async () => {
    const { api, view, puts, row, saves } = await openCloudEditor(tuesday, R2);
    saves.hold();
    const doc = openRoom('saved-a', roomOf(monday), true);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    act(() => resolveDialog(getDialogSnapshot()[0].id, 'theirs'));
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 1 }], ['z', {}]]));
    // The save of what the tab took is on its way.
    await waitFor(() => expect(puts.map(put => put.nodes)).toContainEqual(['a', 'z']), { timeout: 5000 });
    expect(workflowDocuments.updatedAt('saved-a')).toBe(R2);

    // The saved state of another tab changes: every tab's is announced with it.
    act(() => workflowDocuments.markSaved('another-tab', 'its saved content'));
    expect(readRoomStamp(doc)).toBeNull();

    // Once the save is confirmed the room is that revision, and says so.
    await act(async () => { saves.open(); });
    await waitFor(() => expect(readRoomStamp(doc)).toEqual({
      revision: row().updatedAt, content: docContentId(doc, api.current.activeWorkflow),
    }));
    expect(row().updatedAt).not.toBe(R2);
    view.unmount();
  }, 30000);
});

/** The rule from before a room's stamp decided: in a live room every row counts as a save of the room. */
function withLiveRoomWinning(cases: () => void) {
  describe('while a live room wins over every row (LIVE_ROOM_WINS)', () => {
    beforeEach(() => { CloudSaveQueue.liveRoomWins = true; });
    afterEach(() => { CloudSaveQueue.liveRoomWins = LIVE_ROOM_WINS; });
    cases();
  });
}

describe('the save stamp of a room and a revision the save queue only read from the row', () => {
  beforeEach(cloudSetup);
  afterEach(cloudTeardown);

  /** A member whose clean tab is the row at this revision opens the room while nobody is in it. */
  function joinsAlone(room: Y.Doc, saved: Workflow, revision: string) {
    const tab: TabRef = { current: { ...saved } };
    const asked: RoomQuestion[] = [];
    const sync = new RoomSync(arrived(room), 'saved-a', roomHost(tab, {
      role: () => 'cloudMember',
      savedBase: () => ({ content: saved, revision, dirty: false }),
      ask: async question => { asked.push(question); return null; },
    }));
    sync.start(true);
    return { tab, asked, sync };
  }

  it('stays where it is after a save that was refused for a save from outside the session: nothing is sent again, and whoever saved the row is asked', async () => {
    const { api, view, puts, rowNodes, savedElsewhere } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', roomOf(tuesday, { revision: R2 }), true);
    await settle(300);
    const stamp = { revision: R2, content: roomContentId(tuesday) };
    expect(readRoomStamp(doc)).toEqual(stamp);

    // Someone who is not in the session saves the row: the room never held their node, and no stamp follows.
    const outsideWork = workflow('saved-a', 'Team workflow', [...tuesday.nodes, node('outside')]);
    const outside = savedElsewhere(outsideWork);
    const edited = [...api.current.activeWorkflow.nodes, node('mine')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: edited });
    });
    await waitFor(() => expect(workflowDocuments.isConflicted('saved-a')).toBe(true), { timeout: 8000 });

    expect(puts.map(put => put.status)).toEqual([409]);
    expect(workflowDocuments.updatedAt('saved-a')).toBe(R2);
    expect(rowNodes()).toEqual(['a', 'b', 'c', 'outside']);
    expect(readRoomStamp(doc)).toEqual(stamp);

    const author = joinsAlone(doc, outsideWork, outside);
    await waitFor(() => expect(author.asked).toEqual([{ kind: 'saved', workflowName: 'Team workflow' }]));
    expect(tabNodes(author.tab.current)).toEqual([...TUESDAY, ['outside', {}]]);
    author.sync.stop();
    view.unmount();
  }, 30000);

  it('stays where it is when someone outside put the row back to what the tab held before it took the room: that save is not written over', async () => {
    const { api, view, puts, rowNodes, savedElsewhere } = await openCloudEditor(tuesday, R2);
    const session = workflow('saved-a', 'Team workflow', [node('a', { x: 3 }), node('s')]);
    const sessionSave = savedElsewhere(session);
    const putBack = savedElsewhere(tuesday);
    const server = roomOf(session, { revision: sessionSave });
    server.getMap('nodes').set('late', stored('late'));
    const stamp = { revision: sessionSave, content: roomContentId(session) };

    // The room is stamped after the tab's revision: the tab takes it, and its save is refused.
    const doc = openRoom('saved-a', server, true);
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 3 }], ['late', {}], ['s', {}]]));
    await waitFor(() => expect(workflowDocuments.isConflicted('saved-a')).toBe(true), { timeout: 8000 });

    // The row looks like the tab's last save, but the tab is older than the room's stamp: its last save says nothing here.
    expect(puts.map(put => put.status)).toEqual([409]);
    expect(rowNodes()).toEqual(['a', 'b', 'c']);
    expect(readRoomStamp(doc)).toEqual(stamp);

    const author = joinsAlone(doc, tuesday, putBack);
    await waitFor(() => expect(author.asked).toEqual([{ kind: 'saved', workflowName: 'Team workflow' }]));
    author.sync.stop();
    view.unmount();
  }, 30000);

  withLiveRoomWinning(() => it('stays where it is after a refused save whose resend fails, and whoever saved the row from outside is asked', async () => {
    const { api, view, puts, row, rowNodes, saves, savedElsewhere } = await openCloudEditor(tuesday, R2);
    const doc = openRoom('saved-a', roomOf(tuesday, { revision: R2 }), true);
    await settle(300);
    expect(getDialogSnapshot()).toEqual([]);
    const stamp = { revision: R2, content: roomContentId(tuesday) };
    expect(readRoomStamp(doc)).toEqual(stamp);

    // Someone who is not in the session saves the row: the room never held their node.
    const outsideWork = workflow('saved-a', 'Team workflow', [...tuesday.nodes, node('outside')]);
    const outside = savedElsewhere(outsideWork);
    // The member's save is refused, the row is read, and the save sent again does not land.
    saves.failAfterRefusal();
    const edited = [...api.current.activeWorkflow.nodes, node('mine')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: edited });
    });
    await waitFor(() => expect(puts.map(put => put.status)).toEqual([409, 502]), { timeout: 5000 });
    await settle(500);

    // The tab's saves name the outside revision now, which nothing of the tab is confirmed at.
    expect(workflowDocuments.baseline('saved-a')).toMatchObject({ updatedAt: outside, conflict: false, rebased: true });
    expect(rowNodes()).toEqual(['a', 'b', 'c', 'outside']);
    expect(readRoomStamp(doc)).toEqual(stamp);

    // The outside author's clean tab is that revision. Nobody is in the room when they open it.
    const author = joinsAlone(doc, outsideWork, outside);
    await waitFor(() => expect(author.asked).toEqual([{ kind: 'saved', workflowName: 'Team workflow' }]));
    expect(tabNodes(author.tab.current)).toEqual([...TUESDAY, ['outside', {}]]);
    expect(author.sync.bound).toBe(false);
    author.sync.stop();

    // A save of the member's that is confirmed stamps the room again.
    saves.mend();
    const more = [...api.current.activeWorkflow.nodes, node('more')];
    act(() => {
      collabRoom.current?.onNodesChanged(more);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: more });
    });
    await waitFor(() => expect(puts.at(-1)?.status).toBe(200), { timeout: 5000 });
    await waitFor(() => expect(readRoomStamp(doc)).toEqual({
      revision: row().updatedAt, content: roomContentId(api.current.activeWorkflow),
    }));
    expect(row().updatedAt).not.toBe(outside);
    expect(workflowDocuments.baseline('saved-a')?.rebased).toBeUndefined();
    view.unmount();
  }, 30000));

  withLiveRoomWinning(() => it('stays where it is when the row was only moved to a revision that holds what the tab had before it took the room', async () => {
    const { api, view, puts, saves, savedElsewhere } = await openCloudEditor(tuesday, R2);
    // A session saved its work, and someone outside it then put Tuesday's content back: the tab has heard of neither.
    const session = workflow('saved-a', 'Team workflow', [node('a', { x: 3 }), node('s')]);
    const sessionSave = savedElsewhere(session);
    const putBack = savedElsewhere(tuesday);
    const server = roomOf(session, { revision: sessionSave });
    server.getMap('nodes').set('late', stored('late'));
    const stamp = { revision: sessionSave, content: roomContentId(session) };

    // The room is stamped after the tab's revision: the tab takes it. Its save is refused, and the save sent again does not land.
    saves.failAfterRefusal();
    const doc = openRoom('saved-a', server, true);
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['a', { x: 3 }], ['late', {}], ['s', {}]]));
    expect(getDialogSnapshot()).toEqual([]);
    await waitFor(() => expect(puts.map(put => put.status)).toEqual([409, 502]), { timeout: 5000 });
    await settle(500);

    // The row holds at the newer revision what the tab last saved, so the tab's saves name that revision.
    expect(workflowDocuments.baseline('saved-a')).toMatchObject({ updatedAt: putBack, conflict: false, rebased: true });
    // The room is not that revision plus later edits, and does not say so.
    expect(readRoomStamp(doc)).toEqual(stamp);

    const author = joinsAlone(doc, tuesday, putBack);
    await waitFor(() => expect(author.asked).toEqual([{ kind: 'saved', workflowName: 'Team workflow' }]));
    expect(tabNodes(author.tab.current)).toEqual(TUESDAY);
    author.sync.stop();
    view.unmount();
  }, 30000));
});

describe('two team members reach an empty room at the same moment and see each other', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });
  const saved = workflow('wf', 'Team workflow', [node('a', { x: 1 }), node('b')]);

  /** A member at the saved row (revision R2) who sees one other person in the room and answers when the test says. */
  function member(client: number, tab: TabRef) {
    const doc = new Y.Doc();
    doc.clientID = client;
    const asked: RoomQuestion[] = [];
    let answer: (value: RoomAnswer) => void = () => undefined;
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudMember',
      countOthers: () => 1,
      savedBase: () => ({ content: saved, revision: R2, dirty: roomContentId(tab.current!) !== roomContentId(saved) }),
      ask: question => {
        asked.push(question);
        return new Promise<RoomAnswer>(resolve => { answer = resolve; });
      },
    }));
    return { doc, sync, asked, tab, answer: (value: RoomAnswer) => answer(value) };
  }
  /** The room's server passes on what each has written. */
  function relay(server: Y.Doc, ...people: Array<{ doc: Y.Doc }>) {
    for (const person of people) syncTo(person.doc, server);
    for (const person of people) Y.applyUpdate(person.doc, Y.encodeStateAsUpdate(server, Y.encodeStateVector(person.doc)), 'remote');
  }

  it.each([[5, 2000], [2000, 5]])(
    'neither writes before an answer, and the room ends with the version that was kept (client ids %i with unsaved edits, %i at the saved row)',
    async (editedClient, cleanClient) => {
      const server = new Y.Doc();
      // One changed a, deleted b and added c, and has not saved; the other holds the row.
      const edited = member(editedClient, { current: workflow('wf', 'Team workflow', [node('a', { x: 2 }), node('c')]) });
      const clean = member(cleanClient, { current: { ...saved } });
      // Both get the empty room's content before either has written.
      syncFrom(server, edited.doc);
      syncFrom(server, clean.doc);
      edited.sync.start(true);
      clean.sync.start(true);
      // Each leaves the room to the other for a moment; neither puts anything into it.
      await nobodyFillsIt();
      relay(server, edited, clean);

      const nothing = Y.encodeStateAsUpdate(new Y.Doc()).byteLength;
      for (const person of [edited, clean]) {
        expect(Y.encodeStateAsUpdate(person.doc).byteLength).toBe(nothing);
        expect(person.sync.bound).toBe(false);
        expect(person.asked).toEqual([{ kind: 'session', workflowName: 'Team workflow' }]);
      }
      expect(Y.encodeStateAsUpdate(server).byteLength).toBe(nothing);

      edited.answer('mine');
      await vi.advanceTimersByTimeAsync(0);
      expect(edited.sync.bound).toBe(true);
      relay(server, edited, clean);
      // What came differs from the saved row and names no revision: the other is still asked.
      await vi.advanceTimersByTimeAsync(FILL_SETTLE_MS);
      expect(clean.sync.bound).toBe(false);
      clean.answer('theirs');
      await vi.advanceTimersByTimeAsync(0);
      expect(clean.sync.bound).toBe(true);
      relay(server, edited, clean);

      // b is not back and a is not set back, whichever client id is the higher.
      const kept = [['a', { x: 2 }], ['c', {}]];
      expect(roomNodes(server)).toEqual(kept);
      expect(tabNodes(edited.tab.current)).toEqual(kept);
      expect(tabNodes(clean.tab.current)).toEqual(kept);
      edited.sync.stop();
      clean.sync.stop();
    },
  );
});

describe('an empty room against a tab with content', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });
  const row = workflow('wf', 'Team workflow', [node('a'), node('b')]);

  it('stays empty when it was emptied and saved after the joiner\'s row: the tab takes it, and that is no undo step', () => {
    // People in a live session deleted everything, and that was saved as revision R3.
    const emptied = workflow('wf', 'Team workflow', []);
    const server = roomOf(workflow('wf', 'Team workflow', [node('a')]));
    workflowToDoc(emptied, server);
    writeRoomStamp(server, { revision: R3, content: roomContentId(emptied) });
    const tab: TabRef = { current: row };
    const doc = arrived(server);
    const beforeReplace = vi.fn();
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudMember',
      countOthers: () => 2,
      savedBase: () => ({ content: row, revision: R2, dirty: false }),
      beforeReplace,
    }));
    sync.start(true);

    expect(roomNodes(doc)).toEqual([]);
    expect(tabNodes(tab.current)).toEqual([]);
    expect(beforeReplace).not.toHaveBeenCalled();
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it('is filled by the tab when nobody else is in it, as before', () => {
    const tab: TabRef = { current: row };
    const doc = arrived(new Y.Doc());
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudMember',
      savedBase: () => ({ content: row, revision: R2, dirty: false }),
    }));
    sync.start(true);

    expect(roomNodes(doc)).toEqual([['a', {}], ['b', {}]]);
    expect(tabNodes(tab.current)).toEqual([['a', {}], ['b', {}]]);
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it('is taken by a guest whose tab holds what the invitation handed over, without a write, and filled by whoever is there', async () => {
    // The room as its server holds it: nothing yet, not even a name.
    const server = new Y.Doc();
    const tab: TabRef = { current: { ...row, parameters: [{ name: 'threads', type: 'INT', value: 8 }] } };
    const doc = arrived(server);
    const written = vi.fn();
    doc.on('update', (_update: Uint8Array, origin: unknown) => { if (origin !== 'remote') written(); });
    const beforeReplace = vi.fn();
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      role: () => 'cloudGuest',
      countOthers: () => 1,
      openedWith: () => ({ ...tab.current! }),
      beforeReplace,
    }));
    sync.start(true);
    await nobodyFillsIt();

    expect(sync.bound).toBe(true);
    expect(tabNodes(tab.current)).toEqual([]);
    expect(beforeReplace).toHaveBeenCalledTimes(1);
    // Nothing of the guest's can meet the other person's content as a concurrent write, the name and the parameters included.
    expect(written).not.toHaveBeenCalled();
    expect(Y.encodeStateAsUpdate(doc).byteLength).toBe(Y.encodeStateAsUpdate(new Y.Doc()).byteLength);

    // The other person fills the room, with a name and parameters of their own: the guest's tab follows.
    workflowToDoc(workflow('wf', 'Renamed by the member', [node('a', { x: 2 }), node('c')], { parameters: [{ name: 'threads', type: 'INT', value: 16 }] }), server);
    syncFrom(server, doc);
    expect(tabNodes(tab.current)).toEqual([['a', { x: 2 }], ['c', {}]]);
    expect(tab.current?.name).toBe('Renamed by the member');
    expect(tab.current?.parameters?.[0]?.value).toBe(16);
    expect(written).not.toHaveBeenCalled();
    sync.stop();
  });

  it('is not filled when presence cannot be told: that counts as someone', async () => {
    const tab: TabRef = { current: row };
    const doc = arrived(new Y.Doc());
    const asked: RoomQuestion[] = [];
    const sync = new RoomSync(doc, 'wf', roomHost(tab, {
      countOthers: () => null,
      ask: async question => { asked.push(question); return null; },
    }));
    sync.start(true);
    await nobodyFillsIt();

    expect(asked).toEqual([{ kind: 'session', workflowName: 'Team workflow' }]);
    expect(roomNodes(doc)).toEqual([]);
    expect(sync.bound).toBe(false);
    sync.stop();
  });
});

describe('an edit the room never got, on the app\'s own backend', () => {
  const localEditor = { editorMode: false, user: null } as unknown as CloudConfig;
  const MATCH_KEY = 'bionodulo.collab.roomMatch.v1';

  beforeEach(() => {
    cloudSetup();
    transport.COLLAB_TRANSPORT = 'local';
    backend.presence = [];
    store.set(cloudConfigAtom, localEditor);
  });
  afterEach(() => {
    cloudTeardown();
    transport.COLLAB_TRANSPORT = 'cloud';
    backend.presence = [];
  });

  /** The editor as it starts from what this browser stored. */
  function startEditor() {
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    return { api: api as { current: Editor }, view };
  }
  /** An edit on the canvas, as the editor makes one: into the tab and, through the bridge, into the room's document. */
  function canvasEdit(api: { current: Editor }, nodes: Workflow['nodes']) {
    act(() => {
      if (!api.current.history.queuePatch({ nodes })) return;
      collabRoom.current?.onNodesChanged(nodes);
      api.current.editWorkflow(api.current.activeIndex, { nodes });
    });
    act(() => api.current.history.pushHistory());
  }
  /** The workflows this browser remembers a match of, as stored. */
  const remembered = () => (JSON.parse(localStorage.getItem(MATCH_KEY) ?? '{"matched":[]}') as { matched: Array<[string, string]> })
    .matched.map(([id]) => id);
  const storedTab = () => tabNodes((JSON.parse(localStorage.getItem('bionodulo.local.workflows')!) as { workflows: Workflow[] }).workflows[0]);

  /** One tab with node a in a room that holds a; the person then adds a node. */
  async function editInTheRoom(server: Y.Doc) {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [workflow('wf', 'Shared', [node('a')])], activeIndex: 0 }));
    const editor = startEditor();
    const doc = openRoom('wf', server);
    await waitFor(() => expect((connection.docs as RoomDocs).get('wf')?.sync?.bound).toBe(true));
    canvasEdit(editor.api, [...editor.api.current.activeWorkflow.nodes, node('last-minute')]);
    return { ...editor, doc };
  }
  /** The page goes away, and with it everything but what the browser stored. */
  async function closePage(view: { unmount: () => void }) {
    await waitFor(() => expect(storedTab()).toEqual([['a', {}], ['last-minute', {}]]), { timeout: 5000 });
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    const matches = remembered();
    view.unmount();
    act(() => dismissCollab());
    workflowDocuments.reset();
    connection.state = connection.closed;
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    return matches;
  }

  it('is not remembered as agreed when the page closes, and the next session asks instead of dropping it', async () => {
    const server = roomOf(workflow('wf', 'Shared', [node('a')]));
    const { view } = await editInTheRoom(server);
    // The connection has died and nobody has noticed yet: it still reads
    // connected, the edit never reaches the server and nothing is answered.
    expect(await closePage(view)).toEqual([]);
    expect(roomNodes(server)).toEqual([['a', {}]]);

    // The next start: the same browser and the same room, with a guest in it.
    backend.presence = [{ workflow_id: 'wf', session_id: 'session-guest' }];
    const next = startEditor();
    const again = openRoom('wf', server);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    expect(getDialogSnapshot()[0].title).toBe('Two versions of this workflow');
    expect(getDialogSnapshot()[0].choices?.map(choice => choice.label)).toEqual(['Keep mine', 'Use the session\'s version']);
    expect(tabNodes(next.api.current.activeWorkflow)).toEqual([['a', {}], ['last-minute', {}]]);
    syncTo(again, server);
    expect(roomNodes(server)).toEqual([['a', {}]]);
    next.view.unmount();
  }, 20000);

  it('is remembered as agreed once the room has confirmed it: the next session takes what a guest added since, without a question', async () => {
    const server = roomOf(workflow('wf', 'Shared', [node('a')]));
    const { view, doc } = await editInTheRoom(server);
    syncTo(doc, server);
    roomAnswers(connection.docs as RoomDocs, 'wf');
    expect(await closePage(view)).toEqual(['wf']);
    // The guest goes on after the host's page has closed.
    server.getMap('nodes').set('guest-added', stored('guest-added'));

    backend.presence = [{ workflow_id: 'wf', session_id: 'session-guest' }];
    const next = startEditor();
    expect(tabNodes(next.api.current.activeWorkflow)).toEqual([['a', {}], ['last-minute', {}]]);
    openRoom('wf', server);
    const all = [['a', {}], ['guest-added', {}], ['last-minute', {}]];
    await waitFor(() => expect(tabNodes(next.api.current.activeWorkflow)).toEqual(all));
    await settle(300);
    expect(getDialogSnapshot()).toEqual([]);
    expect(roomNodes(server)).toEqual(all);
    next.view.unmount();
  }, 20000);
});

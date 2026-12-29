// The first seconds in a room that is empty while somebody else is in it. They
// may be filling it: the tab waits a moment for what they put in and then goes
// on as with any room. Nothing is decided, and no answer is acted on, while the
// room cannot be seen.

import { act } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { askRoomQuestion } from '../collab/roomQuestions';
import { EMPTY_ROOM_WAIT_MS, FILL_SETTLE_MS, RoomSync, type RoomHost } from '../collab/roomSync';
import { roomContentId, workflowToDoc, writeRoomStamp } from '../collab/yjsDoc';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import type { Workflow } from '../types';
import { node, roomHost, roomNodes, syncFrom, tabNodes, workflow, type TabRef } from './helpers/roomHost';
import '../i18n';

const R1 = '2026-11-23T09:00:00.000Z';
const R2 = '2026-11-24T09:00:00.000Z';
const R3 = '2026-11-25T09:00:00.000Z';

const row = workflow('wf', 'Team workflow', [node('a'), node('b')]);
const withMine = workflow('wf', 'Team workflow', [node('a'), node('b'), node('mine')]);
const ids = (nodes: Array<[string, unknown]>) => nodes.map(([id]) => id);
const dialogs = () => getDialogSnapshot().map(dialog => dialog.id);

/** Time passes, and what waits for it runs. */
const pass = (milliseconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });
const answer = (value: string | null) => act(async () => { resolveDialog(getDialogSnapshot()[0].id, value); });

/** Somebody whose tab holds `content` opens the room, which holds nothing; the connection is the test's. */
function joiner(content: Workflow, overrides: Partial<RoomHost> = {}) {
  const tab: TabRef = { current: content };
  const doc = new Y.Doc();
  // The room as its server holds it.
  const server = new Y.Doc();
  const people = { others: 1 };
  /** What the canvas showed after each change from the room. */
  const shown: string[][] = [];
  const unanswered: boolean[] = [];
  const host = roomHost(tab, {
    role: () => 'cloudMember',
    countOthers: () => people.others,
    savedBase: () => ({ content: row, revision: R2, dirty: roomContentId(tab.current!) !== roomContentId(row) }),
    ask: askRoomQuestion,
    onUnanswered: waiting => { unanswered.push(waiting); },
    ...overrides,
  });
  const apply = host.applyRemote;
  host.applyRemote = change => {
    apply(change);
    shown.push(ids(tabNodes(tab.current)));
  };
  const sync = new RoomSync(doc, 'wf', host);
  // Everything the document gets that the room did not send.
  const written = vi.fn();
  doc.on('update', (_update: Uint8Array, origin: unknown) => { if (origin !== 'remote') written(); });
  /** Somebody in the room fills it: the workflow first, and in a message of its own the revision it was saved at. */
  const fill = (filled: Workflow, revision?: string) => {
    workflowToDoc(filled, server);
    syncFrom(server, doc);
    if (revision) stamp(filled, revision);
  };
  const stamp = (saved: Workflow, revision: string) => {
    writeRoomStamp(server, { revision, content: roomContentId(saved) });
    syncFrom(server, doc);
  };
  return { tab, doc, server, people, shown, unanswered, sync, written, fill, stamp };
}

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => {
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
  vi.useRealTimers();
});

describe('an empty room with somebody in it', () => {
  it('is waited for: what they put in is merged with a member\'s unsaved edits without a question', async () => {
    const { sync, doc, tab, unanswered, written, fill } = joiner(withMine);
    sync.start(true);
    await pass(500);
    expect(sync.bound).toBe(false);
    expect(written).not.toHaveBeenCalled();

    fill(row, R2);
    await pass(FILL_SETTLE_MS);
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b', 'mine']);
    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'mine']);
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(dialogs()).toEqual([]);
    expect(unanswered).toEqual([]);
    sync.stop();
  });

  it('does not empty a guest\'s canvas while the content is on its way', async () => {
    // A guest the invitation handed this content to: it is what the room held
    // when the link was made, so nothing of the guest's own is in it.
    const handed = workflow('wf', 'Team workflow', [node('older')]);
    const { sync, tab, shown, fill } = joiner(handed, { role: () => 'cloudGuest', openedWith: () => handed });
    sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS - 500);
    expect(ids(tabNodes(tab.current))).toEqual(['older']);

    await pass(400);
    fill(row, R2);
    await pass(FILL_SETTLE_MS);
    expect(sync.bound).toBe(true);
    expect(shown).toEqual([['a', 'b']]);
    sync.stop();
  });

  it('gives content that comes at the very end of the time the moment its stamp needs', async () => {
    const { sync, fill, stamp } = joiner(row);
    const theirs = workflow('wf', 'Team workflow', [node('a'), node('b'), node('theirs')]);
    sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS - 50);
    fill(theirs);
    await pass(100);
    expect(dialogs()).toEqual([]);
    stamp(theirs, R2);
    await pass(FILL_SETTLE_MS - 100);
    expect(dialogs()).toEqual([]);
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it('is asked about when nobody puts anything in, after the time they had and not before', async () => {
    const { sync, doc, written, unanswered } = joiner(row);
    sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS - 1);
    expect(dialogs()).toEqual([]);
    expect(unanswered).toEqual([]);
    await pass(1);
    expect(getDialogSnapshot().map(dialog => dialog.title)).toEqual(['Two versions of this workflow']);
    expect(unanswered).toEqual([true]);
    expect(roomNodes(doc)).toEqual([]);
    expect(written).not.toHaveBeenCalled();
    sync.stop();
  });

  it('keeps the time they have when they put something in and take it out again', async () => {
    const { sync, server, doc, fill } = joiner(row);
    sync.start(true);
    await pass(1000);
    fill(workflow('wf', 'Team workflow', [node('a')]));
    await pass(100);
    server.getMap('nodes').delete('a');
    syncFrom(server, doc);
    await pass(EMPTY_ROOM_WAIT_MS - 1100 - 1);
    expect(dialogs()).toEqual([]);
    await pass(1);
    expect(dialogs()).toHaveLength(1);
    sync.stop();
  });

  it('is filled by the tab when they have left by the end of the time', async () => {
    const { sync, doc, people } = joiner(row);
    sync.start(true);
    await pass(1000);
    people.others = 0;
    await pass(EMPTY_ROOM_WAIT_MS - 1000);
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b']);
    expect(dialogs()).toEqual([]);
    sync.stop();
  });

  it('keeps what somebody put in and left at once: the person is asked, and nothing of it is deleted', async () => {
    const { sync, doc, people, written, fill } = joiner(row);
    sync.start(true);
    await pass(500);
    // Without a stamp, as a guest fills a room: alone, that would read as left behind by an old session.
    fill(workflow('wf', 'Team workflow', [node('a'), node('b'), node('theirs')]));
    people.others = 0;
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toHaveLength(1);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b', 'theirs']);
    expect(written).not.toHaveBeenCalled();
    sync.stop();
  });

  it('is asked about when what they put in names no revision, until it does: whoever fills it has edits that are being saved', async () => {
    const { sync, tab, fill, stamp } = joiner(row);
    const theirs = workflow('wf', 'Team workflow', [node('a'), node('b'), node('theirs')]);
    sync.start(true);
    await pass(500);
    fill(theirs);
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toHaveLength(1);
    await pass(1500);
    stamp(theirs, R3);
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toEqual([]);
    expect(sync.bound).toBe(true);
    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'theirs']);
    sync.stop();
  });

  it('is left alone by a tab that leaves the room while it waits', async () => {
    const { sync, written, unanswered, fill } = joiner(row);
    sync.start(true);
    await pass(500);
    sync.stop();
    fill(workflow('wf', 'Team workflow', [node('theirs')]), R1);
    await pass(2 * EMPTY_ROOM_WAIT_MS);
    expect(dialogs()).toEqual([]);
    expect(unanswered).toEqual([]);
    expect(written).not.toHaveBeenCalled();
    expect(sync.bound).toBe(false);
  });
});

describe('content that comes while the question about an empty room is open', () => {
  async function asked(content = row, overrides: Partial<RoomHost> = {}) {
    const participant = joiner(content, overrides);
    participant.sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(dialogs()).toHaveLength(1);
    return { ...participant, question: dialogs()[0] };
  }

  it('closes it when it says what to do: the tab is bound and nothing waits for an answer any more', async () => {
    const { sync, doc, tab, unanswered, fill } = await asked(withMine);
    fill(workflow('wf', 'Team workflow', [node('a'), node('b'), node('session')]), R2);
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toEqual([]);
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b', 'mine', 'session']);
    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'mine', 'session']);
    expect(unanswered).toEqual([true, false]);
    sync.stop();
    expect(unanswered).toEqual([true, false]);
  });

  it('closes it also when what says so comes a second later', async () => {
    const session = workflow('wf', 'Team workflow', [node('a'), node('b'), node('session')]);
    const { sync, question, fill, stamp } = await asked();
    fill(session);
    await pass(1000);
    expect(dialogs()).toEqual([question]);
    stamp(session, R2);
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toEqual([]);
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it('closes it where the people in the room have to be asked for, and then nothing waits for an answer', async () => {
    let slow = false;
    let tell: (count: number) => void = () => undefined;
    const { sync, unanswered, fill } = await asked(row, {
      countOthers: () => (slow ? new Promise(resolve => { tell = resolve; }) : Promise.resolve(1)),
    });
    slow = true;
    fill(row, R2);
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toHaveLength(1);
    // The count that shows the question to be moot, and the one the decision is made with.
    tell(1);
    await pass(0);
    expect(dialogs()).toEqual([]);
    expect(unanswered).toEqual([true, false]);
    expect(sync.bound).toBe(false);
    tell(1);
    await pass(0);
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it('leaves the same question open when it does not, also when whoever put it in has left', async () => {
    const { sync, doc, people, question, written, unanswered, fill } = await asked();
    fill(workflow('wf', 'Team workflow', [node('other')]));
    people.others = 0;
    await pass(FILL_SETTLE_MS);
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(dialogs()).toEqual([question]);
    expect(unanswered).toEqual([true]);
    expect(written).not.toHaveBeenCalled();

    // The answer acts on what the room holds by now.
    await answer('theirs');
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['other']);
    expect(unanswered).toEqual([true, false]);
    sync.stop();
  });

  it('does not take back an answer the person has given', async () => {
    const { sync, doc, fill } = await asked();
    fill(workflow('wf', 'Team workflow', [node('session')]), R2);
    await pass(FILL_SETTLE_MS - 1);
    await answer('mine');
    await pass(FILL_SETTLE_MS);
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b']);
    sync.stop();
  });

  it('does not take it back either when the count that makes the question moot comes in the same moment', async () => {
    let slow = false;
    let tell: (count: number) => void = () => undefined;
    const { sync, doc, fill } = await asked(row, {
      countOthers: () => (slow ? new Promise(resolve => { tell = resolve; }) : Promise.resolve(1)),
    });
    slow = true;
    fill(workflow('wf', 'Team workflow', [node('session')]), R2);
    await pass(FILL_SETTLE_MS);
    await act(async () => {
      resolveDialog(getDialogSnapshot()[0].id, 'mine');
      tell(1);
    });
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b']);
    sync.stop();
  });
});

describe('a room that is away', () => {
  it('ends the wait; the people get their time anew once its content has arrived again', async () => {
    const { sync, people, written } = joiner(row);
    sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS - 100);
    // The connection closes, and with it goes what is known of the people.
    sync.markAway();
    people.others = 0;
    await pass(2 * EMPTY_ROOM_WAIT_MS);
    expect(dialogs()).toEqual([]);
    expect(written).not.toHaveBeenCalled();

    people.others = 1;
    sync.markSynced();
    await pass(EMPTY_ROOM_WAIT_MS - 1);
    expect(dialogs()).toEqual([]);
    await pass(1);
    expect(dialogs()).toHaveLength(1);
    sync.stop();
  });

  it('is decided about with the content it brings when it is back', async () => {
    const { sync, doc, fill } = joiner(withMine);
    sync.start(true);
    await pass(1000);
    sync.markAway();
    fill(row, R2);
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(sync.bound).toBe(false);
    sync.markSynced();
    expect(sync.bound).toBe(true);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b', 'mine']);
    sync.stop();
  });

  it('makes a count of the people that comes late worth nothing', async () => {
    let tell: (count: number) => void = () => undefined;
    const counts = vi.fn(() => new Promise<number>(resolve => { tell = resolve; }));
    const { sync, written } = joiner(row, { countOthers: counts });
    sync.start(true);
    const early = tell;
    sync.markAway();
    // Nobody in the room: said of a room that is gone by now.
    early(0);
    await pass(0);
    expect(sync.bound).toBe(false);
    expect(written).not.toHaveBeenCalled();
    expect(counts).toHaveBeenCalledTimes(1);

    sync.markSynced();
    expect(counts).toHaveBeenCalledTimes(2);
    tell(1);
    await pass(EMPTY_ROOM_WAIT_MS);
    // The time is over and the people are counted once more, but the room goes away and comes back: their time begins anew.
    expect(counts).toHaveBeenCalledTimes(3);
    const late = tell;
    sync.markAway();
    sync.markSynced();
    late(1);
    await pass(0);
    expect(counts).toHaveBeenCalledTimes(4);
    tell(1);
    await pass(EMPTY_ROOM_WAIT_MS - 1);
    expect(dialogs()).toEqual([]);
    await pass(1);
    tell(1);
    await pass(0);
    expect(dialogs()).toHaveLength(1);
    sync.stop();
  });

  it('makes it worth nothing also when the room is back before the count comes: the people are counted again', async () => {
    let tell: (count: number) => void = () => undefined;
    const counts = vi.fn(() => new Promise<number>(resolve => { tell = resolve; }));
    const { sync, written, fill } = joiner(row, { countOthers: counts });
    sync.start(true);
    const early = tell;
    sync.markAway();
    fill(workflow('wf', 'Team workflow', [node('theirs')]));
    sync.markSynced();
    expect(counts).toHaveBeenCalledTimes(1);
    early(0);
    await pass(0);
    expect(counts).toHaveBeenCalledTimes(2);
    expect(written).not.toHaveBeenCalled();
    tell(1);
    await pass(0);
    expect(dialogs()).toHaveLength(1);
    expect(written).not.toHaveBeenCalled();
    sync.stop();
  });

  it('does not get an answer that is given while it is away: what somebody put in meanwhile is still there, and the person is asked again', async () => {
    const { sync, doc, written, unanswered, fill } = joiner(row);
    sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS);
    sync.markAway();
    await answer('mine');
    expect(written).not.toHaveBeenCalled();
    expect(sync.bound).toBe(false);
    expect(unanswered).toEqual([true, false]);

    // The connection is back, with what a teammate put into the empty room.
    fill(workflow('wf', 'Team workflow', [node('theirs')]));
    sync.markSynced();
    await pass(0);
    expect(ids(roomNodes(doc))).toEqual(['theirs']);
    expect(written).not.toHaveBeenCalled();
    expect(dialogs()).toHaveLength(1);
    await answer('mine');
    expect(ids(roomNodes(doc))).toEqual(['a', 'b']);
    expect(sync.bound).toBe(true);
    sync.stop();
  });

  it.each([
    ['about the saved version', { savedSince: false }],
    ['about entries both sides changed', { savedSince: true }],
  ])('does not get the answer to a question %s either', async (_kind, { savedSince }) => {
    // The room holds edits on an older revision with nobody in it, or on a later one a change of what was changed here too.
    const edited = workflow('wf', 'Team workflow', [node('a', { x: 1 }), node('b')]);
    const { sync, doc, written, people, fill } = joiner(savedSince ? edited : row);
    people.others = 0;
    const theirs = workflow('wf', 'Team workflow', [node('a', { x: 2 }), node('b')]);
    fill(theirs);
    if (savedSince) writeRoomStamp(doc, { revision: R2, content: 'of the saved one' });
    else writeRoomStamp(doc, { revision: R1, content: 'of the saved one' });
    written.mockClear();
    sync.start(true);
    await pass(0);
    expect(dialogs()).toHaveLength(1);
    sync.markAway();
    await answer('mine');
    expect(written).not.toHaveBeenCalled();
    expect(roomNodes(doc)).toEqual([['a', { x: 2 }], ['b', {}]]);

    sync.markSynced();
    await pass(0);
    expect(dialogs()).toHaveLength(1);
    await answer('mine');
    expect(sync.bound).toBe(true);
    expect(roomNodes(doc)).toEqual(savedSince ? [['a', { x: 1 }], ['b', {}]] : [['a', {}], ['b', {}]]);
    sync.stop();
  });

  it('does not close an open question, and what it brings back can: it is looked at when it has arrived', async () => {
    const { sync, fill } = joiner(row);
    sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS);
    const [question] = dialogs();
    sync.markAway();
    fill(row, R2);
    await pass(EMPTY_ROOM_WAIT_MS);
    // Neither closed nor asked a second time by a connection that came and went.
    expect(dialogs()).toEqual([question]);
    sync.markSynced();
    await pass(FILL_SETTLE_MS);
    expect(dialogs()).toEqual([]);
    expect(sync.bound).toBe(true);
    sync.stop();
  });
});

describe('a question about an empty room that was put off', () => {
  async function putOff() {
    const participant = joiner(row);
    participant.sync.start(true);
    await pass(EMPTY_ROOM_WAIT_MS);
    await answer(null);
    expect(dialogs()).toEqual([]);
    expect(participant.unanswered).toEqual([true]);
    return participant;
  }

  it('is asked again at once when the person asks for it, and not by a connection that came back', async () => {
    const { sync } = await putOff();
    sync.markAway();
    sync.markSynced();
    await pass(2 * EMPTY_ROOM_WAIT_MS);
    expect(dialogs()).toEqual([]);
    // The badge's button.
    sync.resume();
    await pass(0);
    expect(dialogs()).toHaveLength(1);
    sync.stop();
  });

  it('does not fill the room when the tab comes back on screen before its connection: the room is met anew', async () => {
    const { sync, doc, people, written } = await putOff();
    // Another tab on screen: the connection goes, and what was known of the people.
    sync.markAway();
    people.others = 0;
    sync.resume();
    await pass(EMPTY_ROOM_WAIT_MS);
    expect(roomNodes(doc)).toEqual([]);
    expect(written).not.toHaveBeenCalled();

    people.others = 1;
    sync.markSynced();
    await pass(EMPTY_ROOM_WAIT_MS - 1);
    expect(dialogs()).toEqual([]);
    await pass(1);
    expect(dialogs()).toHaveLength(1);
    sync.stop();
  });

  it('leaves no mark once the tab is bound without being asked again', async () => {
    const { sync, unanswered, fill } = await putOff();
    sync.markAway();
    sync.resume();
    fill(row, R2);
    sync.markSynced();
    expect(sync.bound).toBe(true);
    expect(unanswered).toEqual([true, false]);
    sync.stop();
    expect(unanswered).toEqual([true, false]);
  });

  it('leaves no mark once the room was left, also while its content was on its way', async () => {
    const { sync, unanswered } = await putOff();
    sync.markAway();
    sync.resume();
    sync.stop();
    expect(unanswered).toEqual([true, false]);
  });
});

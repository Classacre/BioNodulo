// Several people in one shared workflow of the hosted editor, each of them the
// editor's own modules against a stand-in website and room (helpers/roomSim).
// One case per way in which a tab, the room and the saved row can meet: in none
// of them may an older version replace a newer one without a question.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const clock = vi.hoisted(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-24T08:00:00Z') });
  return true;
});

import { act } from '@testing-library/react';
import * as Y from 'yjs';
import { RoomSync } from '../collab/roomSync';
import { roomContentId } from '../collab/yjsDoc';
import { arrived, node, roomHost, roomNodes, roomOf, tabNodes, workflow, type TabRef } from './helpers/roomHost';
import { Client, nodesOf, rng, ROOM, roomNodesOf, rowNodesOf, seedRow, Sim, startClock, installSim } from './helpers/roomSim';

vi.mock('../state/logging', () => ({ logError: () => undefined }));

const CONFLICT_NOTICE = 'Someone else changed this workflow';

beforeEach(() => {
  expect(clock).toBe(true);
  vi.stubEnv('VITE_COLLAB_PROVIDER', 'durable-objects');
  vi.stubEnv('VITE_COLLAB_HOST', 'rooms.test');
  vi.stubEnv('VITE_EDITOR_API_BASE', '/api');
  startClock();
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => { vi.unstubAllEnvs(); });

function start(seed: number, nodes: Record<string, string>, delay?: [number, number]): Sim {
  const sim = new Sim(rng(seed), delay);
  installSim(sim);
  seedRow(sim, nodes);
  return sim;
}

/** A team member opens the workflow from the team's list. */
async function member(sim: Sim, key: string, user = key): Promise<Client> {
  const client = new Client(sim, key, 'member', user);
  await client.boot();
  await sim.until(`${key} has the row`, () => Boolean(client.tab) && client.api.current!.cloudRestored);
  return client;
}

/** Someone opens the share link. `account`: they are signed in to a team of their own. */
async function guest(sim: Sim, key: string, kind: 'guest' | 'viewer' = 'guest', account = false): Promise<Client> {
  const client = new Client(sim, key, kind);
  client.account = account;
  await client.boot();
  await sim.until(`${key} is in the session`, () => client.connection.synced && Boolean(client.tab));
  await sim.step(1000);
  return client;
}

/**
 * Someone opens the share link on a line that is dead before the room's
 * content ever arrives: the invitation is redeemed over HTTP, the socket opens
 * and nothing passes through it.
 */
async function guestWithoutARoom(sim: Sim, key: string, account = false): Promise<Client> {
  const client = new Client(sim, key, 'guest');
  client.account = account;
  client.dieLine();
  await client.boot();
  await sim.until(`${key} has the invitation`, () => Boolean(client.tab));
  await sim.step(2000);
  expect(client.connection.synced).toBe(false);
  return client;
}

/** Presses "Create link": the tab's room opens. */
async function live(sim: Sim, client: Client): Promise<void> {
  client.share();
  await sim.until(`${client.key} is in the session`, () => client.connection.synced);
  await sim.step(800);
}

const undo = (client: Client) => act(async () => { client.api.current!.history.undo(); });
const stateOf = (client: Client) => client.api.current!.saveStateOf('wf');
const notices = (client: Client) => client.m.notifications.getNotificationsSnapshot().map(notice => notice.title);
const room = (sim: Sim) => roomNodesOf(sim.room(ROOM));
const refusals = (sim: Sim) => sim.log.filter(line => line.includes('refused 409')).length;
const end = async (...clients: Client[]) => { for (const client of clients) if (client.alive) await client.kill(); };

describe('a team member joins', () => {
  it('K1 with a clean tab at the stamped revision: the tab is bound and nothing is written', async () => {
    const sim = start(1, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.set('a', 'ann-1'); await sim.step(4000);
    const saved = sim.rows.get('wf')!.updatedAt;
    const ben = await member(sim, 'ben'); await live(sim, ben); await sim.step(3000);

    expect(ben.dialogs()).toHaveLength(0);
    expect(nodesOf(ben.tab)).toEqual({ a: 'ann-1', b: '1' });
    expect(stateOf(ben)).toBe('saved');
    expect(ben.api.current!.history.canUndo()).toBe(false);
    expect(sim.rows.get('wf')!.updatedAt).toBe(saved);
    await end(ann, ben);
  }, 120_000);

  it('K2 with a clean older tab into an ended session whose save is the newest: takes the room, and a later edit is saved', async () => {
    const sim = start(21, { a: '1', b: '1' });
    const dora = await member(sim, 'dora');
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.set('a', 'ann'); await sim.step(4000);
    ann.leave(); await sim.step(500); await ann.kill();

    await live(sim, dora); await sim.step(3000);
    expect(nodesOf(dora.tab)).toEqual({ a: 'ann', b: '1' });
    expect(dora.dialogs()).toHaveLength(0);
    expect(dora.api.current!.history.canUndo()).toBe(false);
    dora.set('b', 'dora'); await sim.step(4000);

    expect(stateOf(dora)).toBe('saved');
    expect(rowNodesOf(sim)).toEqual({ a: 'ann', b: 'dora' });
    expect(room(sim)).toEqual({ a: 'ann', b: 'dora' });
    await end(dora);
  }, 120_000);

  /** Dora's tab is open since the morning; a session ends; a colleague saves the row afterwards, outside any session. */
  async function staleTabAfterALaterSave(seed: number, later: (cat: Client) => void) {
    const sim = start(seed, { a: '1', b: '1' });
    const dora = await member(sim, 'dora');
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.set('a', 'ann-in-session'); await sim.step(4000);
    ann.leave(); await sim.step(500); await ann.kill(); await sim.step(500);
    const cat = await member(sim, 'cat');
    later(cat); await sim.step(4000);
    expect(stateOf(cat)).toBe('saved');
    await cat.kill(); await sim.step(500);
    return { sim, dora, saved: rowNodesOf(sim) };
  }

  it('K3 with a clean older tab when a colleague saved the row after the session: the row keeps the colleague\'s work and the tab is in conflict', async () => {
    const { sim, dora, saved } = await staleTabAfterALaterSave(16, cat => { cat.set('b', 'cat-today'); cat.add('d', 'cat-new'); });
    expect(saved).toEqual({ a: 'ann-in-session', b: 'cat-today', d: 'cat-new' });
    await live(sim, dora); await sim.step(5000);

    expect(rowNodesOf(sim)).toEqual(saved);
    expect(stateOf(dora)).toBe('conflict');
    expect(notices(dora)).toContain(CONFLICT_NOTICE);
    expect(sim.rows.size).toBe(1);
    await end(dora);
  }, 120_000);

  it('K4 the same with an edit of their own in the older tab: in conflict, and the row keeps the colleague\'s work', async () => {
    const { sim, dora, saved } = await staleTabAfterALaterSave(16, cat => { cat.set('b', 'cat-today'); cat.add('d', 'cat-new'); });
    dora.add('x', 'dora-own'); await sim.step(4000);
    expect(stateOf(dora)).toBe('conflict');
    await live(sim, dora); await sim.step(5000);
    for (const dialog of dora.dialogs()) dora.answer(dialog.choices?.find(choice => choice.primary)?.value ?? null);
    await sim.step(5000);

    expect(rowNodesOf(sim)).toEqual(saved);
    expect(stateOf(dora)).toBe('conflict');
    expect(nodesOf(dora.tab).x).toBe('dora-own');
    await end(dora);
  }, 120_000);

  it('K24 the same when the colleague put the workflow back to exactly what the older tab holds: that save is not written over', async () => {
    const { sim, dora, saved } = await staleTabAfterALaterSave(24, cat => { cat.set('a', '1'); });
    expect(saved).toEqual({ a: '1', b: '1' });
    const revision = sim.rows.get('wf')!.updatedAt;
    await live(sim, dora); await sim.step(5000);

    expect(nodesOf(dora.tab)).toEqual({ a: 'ann-in-session', b: '1' });
    expect(rowNodesOf(sim)).toEqual(saved);
    expect(sim.rows.get('wf')!.updatedAt).toBe(revision);
    expect(stateOf(dora)).toBe('conflict');
    expect(notices(dora)).toContain(CONFLICT_NOTICE);
    await end(dora);
  }, 120_000);
});

describe('undo after joining', () => {
  /** Carol has the workflow open since the morning; Ann and Ben work in a session and save. */
  async function noon(seed: number) {
    const sim = start(seed, { a: 'morning', b: 'morning', c: 'morning' });
    const carol = await member(sim, 'carol');
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const ben = await member(sim, 'ben'); await live(sim, ben);
    ann.set('a', 'ann-noon'); await sim.step(2000);
    ben.set('b', 'ben-noon'); await sim.step(4000);
    return { sim, carol, ann, ben };
  }

  it('K5 takes back only what the joiner did: the room, the row and the others keep the session\'s work', async () => {
    const { sim, carol, ann, ben } = await noon(12);
    const session = { a: 'ann-noon', b: 'ben-noon', c: 'morning' };
    await live(sim, carol); await sim.step(3000);
    expect(nodesOf(carol.tab)).toEqual(session);
    expect(carol.dialogs()).toHaveLength(0);

    // Once without an edit of her own.
    await undo(carol); await sim.step(4000);
    expect(room(sim)).toEqual(session);
    expect(rowNodesOf(sim)).toEqual(session);

    // She adds a step and takes it back, with one key press too many.
    carol.add('x', 'carol-x'); await sim.step(500);
    await undo(carol); await sim.step(500);
    await undo(carol); await sim.step(4000);
    for (const tab of [carol, ann, ben]) expect(nodesOf(tab.tab)).toEqual(session);
    expect(room(sim)).toEqual(session);
    expect(rowNodesOf(sim)).toEqual(session);
    await end(ann, ben, carol);
  }, 120_000);

  it('K6 after a join that merged an unsaved change of the joiner\'s own: undo takes back that change only', async () => {
    const { sim, carol, ann, ben } = await noon(13);
    carol.set('c', 'carol-own');
    await live(sim, carol); await sim.step(4000);
    for (const dialog of carol.dialogs()) carol.answer(dialog.choices?.find(choice => choice.primary)?.value ?? null);
    await sim.step(4000);
    const merged = { a: 'ann-noon', b: 'ben-noon', c: 'carol-own' };
    expect(nodesOf(carol.tab)).toEqual(merged);
    expect(room(sim)).toEqual(merged);

    await undo(carol); await sim.step(5000);
    const session = { a: 'ann-noon', b: 'ben-noon', c: 'morning' };
    for (const tab of [carol, ann, ben]) expect(nodesOf(tab.tab)).toEqual(session);
    expect(room(sim)).toEqual(session);
    expect(rowNodesOf(sim)).toEqual(session);
    await end(ann, ben, carol);
  }, 120_000);

  it('K27 does not refill a workflow the members emptied and saved', async () => {
    const sim = start(27, { a: '1', b: '1' });
    const dora = await member(sim, 'dora');
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.del('a'); ann.del('b'); await sim.step(4000);
    expect(rowNodesOf(sim)).toEqual({});

    await live(sim, dora); await sim.step(3000);
    expect(nodesOf(dora.tab)).toEqual({});
    await undo(dora); await sim.step(4000);

    expect(nodesOf(dora.tab)).toEqual({});
    expect(nodesOf(ann.tab)).toEqual({});
    expect(room(sim)).toEqual({});
    expect(rowNodesOf(sim)).toEqual({});
    await end(ann, dora);
  }, 120_000);

  describe('K22 on the app\'s own backend', () => {
    // The guest's tab holds what it held when it was last in this room.
    const mine = workflow('wf', 'Shared', [node('mine')]);

    it('a guest who takes a room that holds something has no undo step for it', () => {
      const tab: TabRef = { current: mine };
      const beforeReplace = vi.fn();
      const doc = arrived(roomOf(workflow('wf', 'Shared', [node('theirs')])));
      const sync = new RoomSync(doc, 'wf', roomHost(tab, {
        role: () => 'localGuest', countOthers: () => 1, matched: () => roomContentId(mine), beforeReplace,
      }));
      sync.start(true);

      expect(sync.bound).toBe(true);
      expect(tabNodes(tab.current)).toEqual([['theirs', {}]]);
      expect(roomNodes(doc)).toEqual([['theirs', {}]]);
      expect(beforeReplace).not.toHaveBeenCalled();
      sync.stop();
    });

    it('a guest who takes an empty room that nobody ever filled keeps the step that brings their workflow back', async () => {
      vi.useRealTimers();
      vi.useFakeTimers();
      try {
        const tab: TabRef = { current: mine };
        const beforeReplace = vi.fn();
        const sync = new RoomSync(new Y.Doc(), 'wf', roomHost(tab, {
          role: () => 'localGuest', countOthers: () => 1, matched: () => roomContentId(mine), beforeReplace,
        }));
        sync.start(true);
        await vi.advanceTimersByTimeAsync(4000);

        expect(sync.bound).toBe(true);
        expect(tabNodes(tab.current)).toEqual([]);
        expect(beforeReplace).toHaveBeenCalledTimes(1);
        sync.stop();
      } finally {
        vi.useRealTimers();
        vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-24T08:00:00Z') });
      }
    });
  });
});

describe('a save that is refused in a live session', () => {
  it('K7 three members edit at once: nobody ends in conflict, and every edit is in the room and in the row', async () => {
    const sim = start(14, { a: '1' }, [40, 300]);
    const people: Client[] = [];
    for (const key of ['m1', 'm2', 'm3']) { const one = await member(sim, key); people.push(one); await live(sim, one); }
    const random = rng(99);
    const conflicts: string[] = [];
    for (let edit = 0; edit < 40; edit += 1) {
      random.pick(people).add(`n${edit}`, 'v');
      await sim.step(random.pick([100, 300, 700, 1300]), 50);
      for (const one of people) if (one.save?.conflict) conflicts.push(`${one.key} after edit ${edit}`);
    }
    await sim.step(20_000, 100);

    expect(conflicts).toEqual([]);
    expect(people.map(stateOf)).toEqual(['saved', 'saved', 'saved']);
    const expected = Object.fromEntries([['a', '1'], ...Array.from({ length: 40 }, (_, edit) => [`n${edit}`, 'v'])]);
    expect(room(sim)).toEqual(expected);
    expect(rowNodesOf(sim)).toEqual(expected);
    // The case is about refusals: without one it says nothing.
    expect(refusals(sim)).toBeGreaterThan(0);
    await end(...people);
  }, 240_000);

  it('K8 after a save from outside the session: whoever is refused is in conflict, the outside save stays, and Load latest ends it for everybody', async () => {
    const sim = start(8, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const ben = await member(sim, 'ben'); await live(sim, ben);
    // A second window of Ann's that is not in the session.
    const window = await member(sim, 'ann-2', 'ann');
    window.set('b', 'outside'); await sim.step(4000);
    expect(stateOf(window)).toBe('saved');
    const outside = { a: '1', b: 'outside' };

    ben.set('a', 'ben-1'); await sim.step(8000);
    expect(rowNodesOf(sim)).toEqual(outside);
    expect(stateOf(ben)).toBe('conflict');
    expect(notices(ben)).toContain(CONFLICT_NOTICE);

    await act(async () => { void ben.api.current!.loadLatest('wf'); });
    await sim.step(8000);
    expect(rowNodesOf(sim)).toEqual(outside);
    expect(room(sim)).toEqual(outside);
    for (const tab of [ann, ben]) {
      expect(nodesOf(tab.tab)).toEqual(outside);
      expect(stateOf(tab)).toBe('saved');
    }
    await end(ann, ben, window);
  }, 120_000);

  for (const third of ['member', 'guest'] as const) {
    it(`K9 after a member reloaded the page and saved outside the session (the third person is a ${third}): their work stays in the row`, async () => {
      const sim = start(15, { a: '1', b: '1' });
      const ann = await member(sim, 'ann'); await live(sim, ann);
      const ben = await member(sim, 'ben'); await live(sim, ben);
      const cat = third === 'member' ? await member(sim, 'cat') : await guest(sim, 'cat');
      if (third === 'member') await live(sim, cat);
      await ann.kill(); sim.clients.splice(sim.clients.indexOf(ann), 1); await sim.step(500);
      const again = await member(sim, 'ann'); await sim.step(2000);
      again.set('b', 'ann-after-reload'); again.add('d', 'ann-new'); await sim.step(4000);
      const saved = { a: '1', b: 'ann-after-reload', d: 'ann-new' };
      expect(rowNodesOf(sim)).toEqual(saved);
      expect(stateOf(again)).toBe('saved');

      ben.set('a', 'ben-1'); await sim.step(8000);
      expect(rowNodesOf(sim)).toEqual(saved);
      expect(stateOf(ben)).toBe('conflict');
      expect(notices(ben)).toContain(CONFLICT_NOTICE);
      await end(again, ben, cat);
    }, 120_000);
  }

  it('K10 when the line to the room died without a word: the save is held as a conflict, and ends by itself once the line is back', async () => {
    const sim = start(13, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const ben = await member(sim, 'ben'); await live(sim, ben);
    ann.dieLine(); await sim.step(2000);
    ben.set('b', 'ben-work'); ben.add('d', 'ben-new'); await sim.step(3000);
    const bens = { a: '1', b: 'ben-work', d: 'ben-new' };
    expect(rowNodesOf(sim)).toEqual(bens);

    ann.set('a', 'ann-1'); await sim.step(6000);
    expect(rowNodesOf(sim)).toEqual(bens);
    expect(stateOf(ann)).toBe('conflict');

    ann.goOnline(); await sim.step(60_000, 100);
    const both = { a: 'ann-1', b: 'ben-work', d: 'ben-new' };
    expect(stateOf(ann)).toBe('saved');
    expect(stateOf(ben)).toBe('saved');
    expect(room(sim)).toEqual(both);
    expect(rowNodesOf(sim)).toEqual(both);
    await end(ann, ben);
  }, 120_000);

  /** Ann's network is away while Ben saves; back, she types before her socket to the room is. */
  async function backFromABreak(seed: number, meanwhile: (sim: Sim) => Promise<void>) {
    const sim = start(seed, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const ben = await member(sim, 'ben'); await live(sim, ben);
    ann.goOffline(); await sim.step(5000);
    ben.set('b', 'ben-1'); await sim.step(10_000, 100);
    await meanwhile(sim);
    await sim.step(50_000, 100);
    ann.goOnline(); await sim.step(300);
    ann.set('a', 'ann-1'); await sim.step(4000);
    return { sim, ann, ben };
  }

  it('K11 after a break in the network: the conflict the room has settled ends by itself, and later edits are saved', async () => {
    const { sim, ann, ben } = await backFromABreak(3, async () => undefined);
    await sim.step(60_000, 100);
    const both = { a: 'ann-1', b: 'ben-1' };
    expect(stateOf(ann)).toBe('saved');
    expect(nodesOf(ann.tab)).toEqual(both);
    expect(room(sim)).toEqual(both);
    expect(rowNodesOf(sim)).toEqual(both);

    // Ben goes home; Ann works on, alone in the session.
    await ben.kill(); await sim.step(1000);
    ann.set('a', 'ann-2'); await sim.step(8000);
    expect(stateOf(ann)).toBe('saved');
    expect(rowNodesOf(sim)).toEqual({ a: 'ann-2', b: 'ben-1' });
    await end(ann);
  }, 180_000);

  it('K12 after a break during which the row was also saved from outside the session: the conflict stays', async () => {
    const { sim, ann, ben } = await backFromABreak(3, async sim => {
      const cat = await member(sim, 'cat');
      cat.add('x', 'cat-outside'); await sim.step(4000);
      await cat.kill();
    });
    await sim.step(60_000, 100);
    expect(stateOf(ann)).toBe('conflict');
    expect(notices(ann)).toContain(CONFLICT_NOTICE);
    await end(ann, ben);
  }, 180_000);

  for (const [people, how] of [[3, 'looks at another tab'], [3, 'stops the collaboration'], [2, 'looks at another tab'], [2, 'stops the collaboration']] as const) {
    it(`K23 a colleague edits and within a second ${how}, in a session of ${people}: everything is saved, without a conflict`, async () => {
      const sim = start(23, { a: '1', b: '1' });
      const ann = await member(sim, 'ann'); await live(sim, ann);
      const ben = await member(sim, 'ben'); await live(sim, ben);
      const cat = people === 3 ? await member(sim, 'cat') : null;
      if (cat) await live(sim, cat);

      ann.set('a', 'ann-1'); await sim.step(300);
      if (how === 'looks at another tab') act(() => ann.api.current!.addTab());
      else ann.leave();
      await sim.step(300);
      ben.set('b', 'ben-1'); await sim.step(10_000);

      const both = { a: 'ann-1', b: 'ben-1' };
      expect(stateOf(ben)).toBe('saved');
      if (cat) expect(stateOf(cat)).toBe('saved');
      expect(notices(ben)).not.toContain(CONFLICT_NOTICE);
      expect(nodesOf(ben.tab)).toEqual(both);
      expect(rowNodesOf(sim)).toEqual(both);
      await end(ann, ben, ...(cat ? [cat] : []));
    }, 120_000);
  }
});

describe('people who come by a share link, as they are today', () => {
  it('K14 a guest who opens the link afresh into an ended session whose row was saved later: the room takes the saved workflow', async () => {
    const sim = start(41, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.set('a', 'in-session'); await sim.step(4000);
    ann.leave(); await sim.step(500);
    ann.set('b', 'saved-later'); await sim.step(4000);
    const saved = { a: 'in-session', b: 'saved-later' };
    expect(rowNodesOf(sim)).toEqual(saved);
    expect(room(sim)).toEqual({ a: 'in-session', b: '1' });
    await ann.kill();

    const gus = await guest(sim, 'gus'); await sim.step(3000);
    expect(gus.dialogs()).toHaveLength(0);
    expect(nodesOf(gus.tab)).toEqual(saved);
    expect(room(sim)).toEqual(saved);
    await end(gus);
  }, 120_000);

  it('K14 without a revision in the join answer: the guest takes the room, whatever its age', async () => {
    const sim = start(43, { a: '1', b: '1' });
    sim.joinRevision = null;
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.set('a', 'in-session'); await sim.step(4000);
    ann.leave(); await sim.step(500);
    ann.set('b', 'saved-later'); await sim.step(4000);
    await ann.kill();

    const gus = await guest(sim, 'gus'); await sim.step(3000);
    expect(gus.dialogs()).toHaveLength(0);
    expect(nodesOf(gus.tab)).toEqual({ a: 'in-session', b: '1' });
    expect(room(sim)).toEqual({ a: 'in-session', b: '1' });
    expect(rowNodesOf(sim)).toEqual({ a: 'in-session', b: 'saved-later' });
    await end(gus);
  }, 120_000);

  it('K15 the guest\'s line fails before the first sync and a member saves meanwhile: the guest takes the room', async () => {
    const sim = start(44, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = await guestWithoutARoom(sim, 'gus');
    expect(nodesOf(gus.tab)).toEqual({ a: '1', b: '1' });

    ann.set('a', 'ann-while-away'); ann.add('d', 'ann-new'); await sim.step(4000);
    const saved = { a: 'ann-while-away', b: '1', d: 'ann-new' };
    expect(rowNodesOf(sim)).toEqual(saved);
    ann.leave(); await sim.step(500); await ann.kill(); await sim.step(500);

    gus.goOnline(); await sim.step(8000);
    expect(gus.dialogs()).toHaveLength(0);
    expect(nodesOf(gus.tab)).toEqual(saved);
    expect(room(sim)).toEqual(saved);
    expect(rowNodesOf(sim)).toEqual(saved);

    // The member who joins next finds the member's own work, not the guest's old tab.
    const dora = await member(sim, 'dora'); await live(sim, dora); await sim.step(4000);
    expect(nodesOf(dora.tab)).toEqual(saved);
    expect(rowNodesOf(sim)).toEqual(saved);
    await end(gus, dora);
  }, 180_000);

  /** A guest with an account of their own leaves the session, a member saves and goes, the guest comes back alone. */
  async function guestComesBack(seed: number, duringThePause?: (gus: Client) => void) {
    const sim = start(seed, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = await guest(sim, 'gus', 'guest', true);
    gus.leave(); await sim.step(1000);
    duringThePause?.(gus);
    await sim.step(2000);
    ann.set('a', 'ann-after-the-guest'); await sim.step(4000);
    const saved = rowNodesOf(sim);
    return { sim, ann, gus, saved };
  }

  it('K16 a guest who comes back with the tab they left: it takes the room and nothing of the member\'s is replaced', async () => {
    const { sim, ann, gus, saved } = await guestComesBack(45);
    ann.leave(); await sim.step(500); await ann.kill(); await sim.step(500);

    gus.share(); await gus.settled(); await sim.step(8000);
    expect(gus.dialogs()).toHaveLength(0);
    expect(nodesOf(gus.tab)).toEqual(saved);
    expect(room(sim)).toEqual(saved);
    expect(rowNodesOf(sim)).toEqual(saved);
    await end(gus);
  }, 180_000);

  it('K17 a guest who edited during the pause and comes back while the member is there: they are asked, and keep theirs', async () => {
    const { sim, ann, gus, saved } = await guestComesBack(46, one => one.add('g', 'guest-in-the-pause'));
    gus.share(); await gus.settled(); await sim.step(8000);

    const [question] = gus.dialogs();
    expect(question).toBeDefined();
    expect(String(question.title)).toBe('Two versions of this workflow');
    gus.answer(question.choices!.find(choice => String(choice.label) === "Use the session's version")!.value);
    await sim.step(8000);

    expect(nodesOf(gus.tab)).toEqual(saved);
    expect(room(sim)).toEqual(saved);
    expect(rowNodesOf(sim)).toEqual(saved);
    // What they had is still open, in a tab of its own.
    const copies = gus.api.current!.workflows.filter(wf => wf.id !== 'wf').map(nodesOf);
    expect(copies).toContainEqual({ a: '1', b: '1', g: 'guest-in-the-pause' });
    await end(ann, gus);
  }, 180_000);

  it('K18 the same guest, alone, keeps theirs: the room names no saved revision, and the next member is asked', async () => {
    const { sim, ann, gus } = await guestComesBack(47, one => one.add('g', 'guest-in-the-pause'));
    ann.leave(); await sim.step(500); await ann.kill(); await sim.step(500);
    const saved = rowNodesOf(sim);
    gus.share(); await gus.settled(); await sim.step(8000);

    const [question] = gus.dialogs();
    expect(question).toBeDefined();
    gus.answer(question.choices!.find(choice => String(choice.label) === 'Keep mine')!.value);
    await sim.step(8000);
    // Their own version is in the room now, and the saved row is untouched.
    const theirs = { a: '1', b: '1', g: 'guest-in-the-pause' };
    expect(nodesOf(gus.tab)).toEqual(theirs);
    expect(room(sim)).toEqual(theirs);
    expect(rowNodesOf(sim)).toEqual(saved);

    // A member who joins is asked: nobody can name a saved revision this room holds.
    const dora = await member(sim, 'dora'); await live(sim, dora); await sim.step(5000);
    expect(dora.dialogs()).toHaveLength(1);
    expect(nodesOf(dora.tab)).toEqual(saved);
    expect(room(sim)).toEqual(theirs);
    expect(rowNodesOf(sim)).toEqual(saved);
    await end(gus, dora);
  }, 180_000);

  it('K19 the members emptied the workflow and saved: a guest from before does not refill the room', async () => {
    const sim = start(48, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = await guest(sim, 'gus', 'guest', true);
    gus.leave(); await sim.step(1000);
    ann.del('a'); ann.del('b'); await sim.step(5000);
    expect(rowNodesOf(sim)).toEqual({});
    expect(room(sim)).toEqual({});
    // Nobody is left in the room: the guest is alone with it.
    ann.leave(); await sim.step(500); await ann.kill(); await sim.step(1000);

    gus.share(); await gus.settled(); await sim.step(8000);
    expect(gus.dialogs()).toHaveLength(0);
    expect(nodesOf(gus.tab)).toEqual({});
    expect(room(sim)).toEqual({});
    expect(rowNodesOf(sim)).toEqual({});
    await end(gus);
  }, 180_000);

  for (const account of [false, true]) {
    it(`K20 a guest${account ? ' with an account' : ''} whose connection is down: their work is shown as not sent, and goes out when it is back`, async () => {
      const sim = start(49, { a: '1', b: '1' });
      const ann = await member(sim, 'ann'); await live(sim, ann);
      const gus = await guest(sim, 'gus', 'guest', account);
      expect(stateOf(gus)).toBe('saved');

      gus.goOffline(); await sim.step(2000);
      gus.add('g1', 'offline-1'); await sim.step(40_000, 200);
      gus.add('g2', 'offline-2'); await sim.step(60_000, 200);

      expect(stateOf(gus)).toBe('unsent');
      expect(gus.api.current!.dirtyIds.has('wf')).toBe(true);
      const leaving = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(leaving);
      expect(leaving.defaultPrevented).toBe(true);

      // However long the reconnect takes (the backoff grows while the line is down).
      gus.goOnline();
      await sim.until('the guest is in the session again', () => gus.connection.synced, 120_000);
      await sim.step(2000, 100);
      const both = { a: '1', b: '1', g1: 'offline-1', g2: 'offline-2' };
      expect(stateOf(gus)).toBe('saved');
      expect(room(sim)).toEqual(both);
      expect(nodesOf(ann.tab)).toEqual(both);
      await end(ann, gus);
    }, 180_000);
  }

  it('K21 a viewer who joins a room that holds something takes it and writes nothing', async () => {
    const sim = start(42, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    ann.set('a', 'ann-1'); await sim.step(4000);
    const revision = sim.rows.get('wf')!.updatedAt;
    const updates = sim.room(ROOM).storage.length;

    const vic = await guest(sim, 'vic', 'viewer'); await sim.step(3000);
    expect(nodesOf(vic.tab)).toEqual({ a: 'ann-1', b: '1' });
    expect(room(sim)).toEqual({ a: 'ann-1', b: '1' });
    expect(sim.room(ROOM).storage.length).toBe(updates);
    expect(sim.rows.get('wf')!.updatedAt).toBe(revision);
    await end(ann, vic);
  }, 120_000);

  /** A guest opens the link while nobody is there, works and leaves; then a member joins. */
  async function guestAlone(seed: number, savedMeanwhile: boolean) {
    const sim = start(seed, { a: '1', b: '1' });
    const gus = await guest(sim, 'gus');
    gus.add('g', 'guest-work'); await sim.step(4000);
    expect(room(sim)).toEqual({ a: '1', b: '1', g: 'guest-work' });
    await gus.kill(); await sim.step(1000);
    if (savedMeanwhile) {
      const cat = await member(sim, 'cat');
      cat.set('b', 'cat-outside'); await sim.step(4000);
      await cat.kill(); await sim.step(500);
    }
    return { sim, saved: rowNodesOf(sim) };
  }

  it('K25 the row has not moved since the guest joined: the member who joins takes the guest\'s work', async () => {
    const { sim, saved } = await guestAlone(50, false);
    const dora = await member(sim, 'dora'); await live(sim, dora); await sim.step(5000);

    expect(dora.dialogs()).toHaveLength(0);
    expect(nodesOf(dora.tab)).toEqual({ ...saved, g: 'guest-work' });
    await sim.step(5000);
    expect(rowNodesOf(sim)).toEqual({ ...saved, g: 'guest-work' });
    await end(dora);
  }, 180_000);

  it('K25 the row was saved after the guest joined: the member is asked, and nothing is replaced unasked', async () => {
    const { sim, saved } = await guestAlone(51, true);
    const revision = sim.rows.get('wf')!.updatedAt;
    const dora = await member(sim, 'dora'); await live(sim, dora); await sim.step(5000);

    expect(dora.dialogs()).toHaveLength(1);
    expect(nodesOf(dora.tab)).toEqual(saved);
    expect(rowNodesOf(sim)).toEqual(saved);
    expect(sim.rows.get('wf')!.updatedAt).toBe(revision);
    await end(dora);
  }, 180_000);

  it('K26 work a guest did before the first sync is shown as not sent, and closing its tab asks', async () => {
    const sim = start(52, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = await guestWithoutARoom(sim, 'gus');
    expect(stateOf(gus)).toBe('saved');

    gus.add('g', 'typed-before-the-room'); await sim.step(2000);
    expect(stateOf(gus)).toBe('unsent');
    const leaving = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(leaving);
    expect(leaving.defaultPrevented).toBe(true);
    await end(ann, gus);
  }, 180_000);

  it('K26 work a guest with an account did after Stop collaboration is shown as not sent', async () => {
    const sim = start(53, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = await guest(sim, 'gus', 'guest', true);
    gus.leave(); await sim.step(2000);
    expect(stateOf(gus)).toBe('saved');

    gus.add('g', 'typed-after-stopping'); await sim.step(2000);
    expect(stateOf(gus)).toBe('unsent');
    const leaving = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(leaving);
    expect(leaving.defaultPrevented).toBe(true);
    await end(ann, gus);
  }, 180_000);
});

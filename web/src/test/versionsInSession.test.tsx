// Restoring a version of a cloud workflow, alone and with others in the
// session: the state before it is kept, one Undo takes it back, everybody has
// the same afterwards, and a change from outside the session is never written
// over. Each person is the editor's own modules (helpers/roomSim).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const clock = vi.hoisted(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-26T08:00:00Z') });
  return true;
});

import { act } from '@testing-library/react';
import { Client, installSim, nodesOf, rng, ROOM, roomNodesOf, rowNodesOf, seedRow, Sim, startClock } from './helpers/roomSim';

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

function start(seed: number, nodes: Record<string, string>): Sim {
  const sim = new Sim(rng(seed));
  installSim(sim);
  seedRow(sim, nodes);
  return sim;
}
async function member(sim: Sim, key: string): Promise<Client> {
  const client = new Client(sim, key, 'member');
  await client.boot();
  await sim.until(`${key} has the row`, () => Boolean(client.tab) && client.api.current!.cloudRestored);
  return client;
}
async function live(sim: Sim, client: Client): Promise<void> {
  client.share();
  await sim.until(`${client.key} is in the session`, () => client.connection.synced);
  await sim.step(800);
}
/** Waits for what a dialog asked for while the clock goes on. */
async function done<T>(sim: Sim, work: Promise<T>): Promise<T | Error> {
  let answer: { value: T | Error } | null = null;
  work.then(value => { answer = { value }; }, (error: Error) => { answer = { value: error }; });
  await sim.until('the answer', () => answer !== null);
  return answer!.value;
}
const undo = (client: Client) => act(async () => { client.api.current!.history.undo(); });
const stateOf = (client: Client) => client.api.current!.saveStateOf('wf');
const notices = (client: Client) => client.m.notifications.getNotificationsSnapshot().map(notice => notice.title);
const kept = (sim: Sim) => (sim.versions.get('wf') ?? []).map(version => nodesOf(version.definition as never));
const end = async (...clients: Client[]) => { for (const client of clients) if (client.alive) await client.kill(); };

describe('a restore', () => {
  it('saves what is on screen first, so the state before it is in a version, and is one Undo', async () => {
    const sim = start(1, { a: '1', b: '1' });
    const ann = await member(sim, 'ann');
    await done(sim, ann.versions().save('The start'));
    // Not saved yet when the restore is asked for: the edit is a moment old.
    ann.set('a', 'edited');
    expect(rowNodesOf(sim)).toEqual({ a: '1', b: '1' });
    expect(await done(sim, ann.versions().restore('v1'))).toBe(true);

    expect(nodesOf(ann.tab)).toEqual({ a: '1', b: '1' });
    expect(rowNodesOf(sim)).toEqual({ a: '1', b: '1' });
    expect(kept(sim)[0]).toEqual({ a: 'edited', b: '1' });
    expect(stateOf(ann)).toBe('saved');
    await sim.step(3000);
    expect(rowNodesOf(sim)).toEqual({ a: '1', b: '1' });

    await undo(ann);
    expect(nodesOf(ann.tab)).toEqual({ a: 'edited', b: '1' });
    await sim.step(3000);
    expect(rowNodesOf(sim)).toEqual({ a: 'edited', b: '1' });
    expect(stateOf(ann)).toBe('saved');
    await end(ann);
  }, 120_000);

  it('reaches the others in the session, is no conflict for them, and can be taken back', async () => {
    const sim = start(2, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const ben = await member(sim, 'ben'); await live(sim, ben);
    await done(sim, ann.versions().save('The start'));
    ben.set('b', 'ben'); ben.add('c', 'ben'); await sim.step(4000);
    expect(nodesOf(ann.tab)).toEqual({ a: '1', b: 'ben', c: 'ben' });

    expect(await done(sim, ann.versions().restore('v1'))).toBe(true);
    await sim.step(4000);
    for (const person of [ann, ben]) {
      expect(nodesOf(person.tab)).toEqual({ a: '1', b: '1' });
      expect(stateOf(person)).toBe('saved');
      expect(notices(person)).not.toContain(CONFLICT_NOTICE);
    }
    expect(roomNodesOf(sim.room(ROOM))).toEqual({ a: '1', b: '1' });
    expect(kept(sim)[0]).toEqual({ a: '1', b: 'ben', c: 'ben' });

    // Ben goes on in the restored workflow, then Ann takes the restore back: his edit stays.
    ben.set('a', 'ben-later'); await sim.step(4000);
    expect(rowNodesOf(sim)).toEqual({ a: 'ben-later', b: '1' });
    await undo(ann); await sim.step(4000);
    for (const person of [ann, ben]) {
      expect(nodesOf(person.tab)).toEqual({ a: 'ben-later', b: 'ben', c: 'ben' });
      expect(notices(person)).not.toContain(CONFLICT_NOTICE);
    }
    expect(rowNodesOf(sim)).toEqual({ a: 'ben-later', b: 'ben', c: 'ben' });
    await end(ann, ben);
  }, 120_000);

  it('goes through when a colleague of the session saved in between, and keeps what they saved', async () => {
    const sim = start(3, { a: '1', b: '1' });
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const ben = await member(sim, 'ben'); await live(sim, ben);
    await done(sim, ann.versions().save('The start'));
    // Ben's edit is in Ann's tab at once; his save moves the row while hers is on its way.
    ben.set('b', 'ben');
    await sim.until('Ann has it', () => nodesOf(ann.tab).b === 'ben');
    await sim.step(900);
    expect(await done(sim, ann.versions().restore('v1'))).toBe(true);
    await sim.step(4000);
    expect(sim.log.some(line => line.includes('refused 409'))).toBe(true);
    expect(kept(sim)[0]).toEqual({ a: '1', b: 'ben' });
    for (const person of [ann, ben]) expect(nodesOf(person.tab)).toEqual({ a: '1', b: '1' });
    expect(rowNodesOf(sim)).toEqual({ a: '1', b: '1' });
    await end(ann, ben);
  }, 120_000);

  it('is refused when somebody outside changed the workflow, and changes nothing anywhere', async () => {
    const sim = start(4, { a: '1' });
    const ann = await member(sim, 'ann');
    await done(sim, ann.versions().save('The start'));
    ann.set('a', 'ann'); await sim.step(4000);
    const cara = await member(sim, 'cara');
    cara.set('a', 'cara'); await sim.step(4000);
    await cara.kill();

    const row = { ...sim.rows.get('wf')! };
    const versions = kept(sim).length;
    const refused = await done(sim, ann.versions().restore('v1'));
    expect(refused).toMatchObject({ name: 'VersionRefusedError', reason: 'moved' });
    expect(sim.rows.get('wf')).toEqual(row);
    expect(kept(sim)).toHaveLength(versions);
    expect(nodesOf(ann.tab)).toEqual({ a: 'ann' });
    // As after a save that was refused: the person chooses.
    expect(stateOf(ann)).toBe('conflict');
    expect(await done(sim, ann.versions().save('Mine'))).toMatchObject({ reason: 'moved' });
    await end(ann);
  }, 120_000);

  it('leaves the tab alone when the line breaks, and its later saves go on', async () => {
    const sim = start(5, { a: '1' });
    const ann = await member(sim, 'ann');
    await done(sim, ann.versions().save('The start'));
    ann.set('a', 'ann'); await sim.step(4000);
    ann.goOffline();
    expect(await done(sim, ann.versions().restore('v1'))).toBeInstanceOf(TypeError);
    expect(nodesOf(ann.tab)).toEqual({ a: 'ann' });
    ann.goOnline();
    ann.set('a', 'later'); await sim.step(4000);
    expect(rowNodesOf(sim)).toEqual({ a: 'later' });
    expect(stateOf(ann)).toBe('saved');
    await end(ann);
  }, 120_000);
});

describe('what somebody else in the session takes away', () => {
  it('is said with the save that loses it, and with no other', async () => {
    const sim = start(6, { a: '1', b: '1' });
    const saves: Array<[string, boolean]> = [];
    sim.onSaved = (_who, body) => {
      const { nodes } = body.definition as { nodes: Array<{ id: string }> };
      saves.push([nodes.map(node => node.id).join(''), body.takenByOthers === true]);
    };
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = new Client(sim, 'gus', 'guest');
    await gus.boot();
    await sim.until('the guest is in', () => Boolean(gus.tab) && gus.connection.synced, 30_000);
    await sim.step(1500);
    ann.add('c', 'ann'); await sim.step(4000);
    gus.add('d', 'gus'); await sim.step(4000);
    ann.del('d'); await sim.step(4000);
    expect(saves.filter(([, taken]) => taken)).toEqual([]);

    for (const id of ['a', 'b', 'c']) gus.del(id);
    await sim.step(4000);
    expect(rowNodesOf(sim)).toEqual({});
    expect(saves.filter(([, taken]) => taken)).toEqual([['', true]]);
    // The next save loses nothing of the kind.
    ann.add('e', 'ann'); await sim.step(4000);
    expect(saves.at(-1)).toEqual(['e', false]);
    await end(ann, gus);
  }, 120_000);

  it('is said again when the save that lost it did not go through', async () => {
    const sim = start(7, { a: '1', b: '1' });
    const flags: boolean[] = [];
    sim.onSaved = (_who, body) => { flags.push(body.takenByOthers === true); };
    const ann = await member(sim, 'ann'); await live(sim, ann);
    const gus = new Client(sim, 'gus', 'guest');
    await gus.boot();
    await sim.until('the guest is in', () => Boolean(gus.tab) && gus.connection.synced, 30_000);
    await sim.step(1500);
    gus.del('b');
    await sim.until('Ann has it', () => !('b' in nodesOf(ann.tab)));
    ann.online = false;
    await sim.step(4000);
    expect(rowNodesOf(sim)).toEqual({ a: '1', b: '1' });
    ann.online = true;
    ann.set('a', 'later');
    await sim.step(8000);
    expect(rowNodesOf(sim)).toEqual({ a: 'later' });
    expect(flags).toEqual([true]);
    await end(ann, gus);
  }, 120_000);
});

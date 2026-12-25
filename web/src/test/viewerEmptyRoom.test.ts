// A viewer who arrives before the room is filled. The tab is bound to the empty
// room with what the invitation brought; everything later arrives as a patch of
// single entries, so nothing used to take away a step the room does not hold.
// Once the room has content, the tab shows exactly what the room holds.
import { act } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { FILL_SETTLE_MS, RoomSync, type RoomHost } from '../collab/roomSync';
import { workflowToDoc } from '../collab/yjsDoc';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import type { Workflow } from '../types';
import { node, roomHost, roomNodes, syncFrom, tabNodes, workflow, type TabRef } from './helpers/roomHost';
import '../i18n';

const invited = workflow('wf', 'Team workflow', [node('a'), node('b'), node('c')]);
const filled = workflow('wf', 'Team workflow', [node('a'), node('b')]);
const ids = (nodes: Array<[string, unknown]>) => nodes.map(([id]) => id);
const pass = (milliseconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });

/** A viewer, bound to the room while it is empty; the connection is the test's. */
function viewer(overrides: Partial<RoomHost> = {}) {
  const tab: TabRef = { current: invited };
  const doc = new Y.Doc();
  const server = new Y.Doc();
  /** How many bridges bind() has made over this document. */
  const bound = { times: 0 };
  const host = roomHost(tab, {
    role: () => 'cloudGuest',
    canWrite: () => false,
    countOthers: () => 1,
    onBound: () => { bound.times += 1; },
    ask: async () => { throw new Error('a viewer must not be asked'); },
    ...overrides,
  });
  const sync = new RoomSync(doc, 'wf', host);
  // Everything the document gets that the room did not send: a viewer writes nothing.
  const written = vi.fn();
  doc.on('update', (_update: Uint8Array, origin: unknown) => { if (origin !== 'remote') written(); });
  return {
    tab, doc, sync, written, bound,
    /** A member fills the room; the updates reach the viewer on the connection it has. */
    fill: (content: Workflow) => {
      workflowToDoc(content, server);
      syncFrom(server, doc);
    },
    /** One more step added to the room afterwards, entry by entry. */
    add: (id: string) => {
      server.transact(() => { server.getMap('nodes').set(id, { id, type: 'fastqc', position: [0, 0], params: {} }); });
      syncFrom(server, doc);
    },
  };
}

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => {
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
  vi.useRealTimers();
});

describe('a viewer bound to an empty room', () => {
  it('shows exactly what the room holds as soon as it has content, while it stays connected', async () => {
    const { sync, doc, tab, written, bound, fill } = viewer();
    sync.start(true);
    expect(sync.bound).toBe(true);
    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'c']);

    fill(filled);
    await pass(FILL_SETTLE_MS);

    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b']);
    expect(ids(roomNodes(doc))).toEqual(['a', 'b']);
    expect(getDialogSnapshot()).toEqual([]);
    expect(written).not.toHaveBeenCalled();
    // One bridge over this document: adopt() would bind a second one.
    expect(bound.times).toBe(1);
    sync.stop();
  });

  it('takes a room that arrives entry by entry once, and follows it as a patch afterwards', async () => {
    const { sync, tab, fill, add } = viewer();
    sync.start(true);

    fill(filled);
    add('z');
    await pass(FILL_SETTLE_MS);
    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'z']);

    // From here on it is an ordinary bound tab: a step the room adds is added.
    add('y');
    await pass(FILL_SETTLE_MS * 4);
    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'y', 'z']);
    sync.stop();
  });

  it('shows what the room holds after a reconnect, when it was filled while the tab was away', async () => {
    const { sync, tab, fill } = viewer();
    sync.start(true);
    sync.markAway();

    fill(filled);
    await pass(FILL_SETTLE_MS * 4);
    sync.markSynced();

    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b']);
    expect(getDialogSnapshot()).toEqual([]);
    sync.stop();
  });

  it('leaves a tab that may write the room alone: it is the one that fills it', async () => {
    const { sync, tab, fill } = viewer({ role: () => 'cloudMember', canWrite: () => true, countOthers: () => 0 });
    sync.start(true);
    expect(sync.bound).toBe(true);

    fill(filled);
    await pass(FILL_SETTLE_MS * 4);

    expect(ids(tabNodes(tab.current))).toEqual(['a', 'b', 'c']);
    sync.stop();
  });
});

import { act, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Awareness } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import { getRoster } from '../collab/awarenessStore';
import { CONFIRM_EDIT_AFTER_MS, STATE_REQUEST_INTERVAL_MS, stateRequest } from '../collab/roomDelivery';
import { RoomDocs } from '../collab/roomDocs';
import type { CollabUser } from '../collab/types';
import { MAX_REFUSED_RENEWALS, TOKEN_RENEW_BEFORE_MS, useCollab } from '../collab/useCollab';

const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'local' as 'local' | 'cloud', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
const auth = vi.hoisted(() => ({ getToken: vi.fn<() => string | null>(), ownSession: () => null }));
const logging = vi.hoisted(() => ({ logError: vi.fn() }));
const website = vi.hoisted(() => {
  class WebsiteApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return { getCollabClientToken: vi.fn(), call: vi.fn(), WebsiteApiError };
});

/** The socket provider as far as useCollab drives it: what it was opened with, its socket, and the events it reports. */
const sockets = vi.hoisted(() => {
  type Handler = (...args: never[]) => void;
  class FakeSocket {
    /** WebSocket.CONNECTING, then OPEN. */
    readyState = 0;
    send = vi.fn<(message: Uint8Array) => void>();
    listeners: Array<(event: { data: ArrayBuffer }) => void> = [];
    addEventListener(_type: string, listener: (event: { data: ArrayBuffer }) => void) { this.listeners.push(listener); }
    receive(...bytes: number[]) { this.listeners.forEach(listener => listener({ data: Uint8Array.from(bytes).buffer })); }
  }
  class FakeProvider {
    static opened: FakeProvider[] = [];
    params: Record<string, string>;
    shouldConnect = true;
    wsconnected = false;
    synced = false;
    // Like the real one, it has a socket (and has said "connecting") before anyone can listen to it.
    ws: FakeSocket | null = new FakeSocket();
    wsUnsuccessfulReconnects = 0;
    private handlers = new Map<string, Set<Handler>>();
    disconnect = vi.fn(() => { this.shouldConnect = false; this.wsconnected = false; this.synced = false; this.ws = null; });
    destroy = vi.fn();
    constructor(
      readonly url: string, readonly room: string, readonly doc: Y.Doc,
      readonly options: { params: Record<string, string>; resyncInterval?: number; awareness: Awareness },
    ) {
      this.params = options.params;
      FakeProvider.opened.push(this);
    }
    on(event: string, handler: Handler) {
      if (!this.handlers.has(event)) this.handlers.set(event, new Set());
      this.handlers.get(event)!.add(handler);
    }
    emit(event: string, ...args: unknown[]) {
      this.handlers.get(event)?.forEach(handler => (handler as (...a: unknown[]) => void)(...args));
    }
    /** The socket opened. The provider sends its own state request now, and the room says what it holds (nothing, by default). */
    open(announcement: ArrayLike<number> = [0, 0, 1, 0]) {
      this.ws!.readyState = 1;
      this.wsconnected = true;
      this.wsUnsuccessfulReconnects = 0;
      this.emit('status', { status: 'connected' });
      this.ws!.receive(...Array.from(announcement));
    }
    /** The room answers a state request: the first answer on a connection is what makes it synced. */
    answer() {
      if (!this.synced) {
        this.synced = true;
        this.emit('sync', true);
      }
      this.ws!.receive(0, 1, 2, 0, 0);
    }
    /** The socket opened and the room sent its content. */
    connect() {
      this.open();
      this.answer();
    }
    /** The server closed the open socket. The provider opens the next one unless it was told not to. */
    close(event: { code: number; reason: string }) {
      this.emit('connection-close', event);
      this.wsconnected = false;
      this.synced = false;
      if (!this.shouldConnect) return;
      this.ws = new FakeSocket();
      this.emit('status', { status: 'connecting' });
    }
    /** A connection attempt the server refused or that never got through. */
    fail() {
      this.wsconnected = false;
      this.synced = false;
      this.emit('connection-error', new Event('error'));
      this.wsUnsuccessfulReconnects += 1;
      this.emit('connection-close', null);
      this.ws = new FakeSocket();
      this.emit('status', { status: 'connecting' });
    }
  }
  return { FakeProvider };
});

/**
 * Makes loading the room's code fail. `await import()` takes a module that
 * exports `then` for a promise, so the yjs import settles the way that export
 * says: with `failure` set it is rejected with it, as the browser rejects the
 * import of a file it cannot fetch; without, the module arrives as usual.
 */
const roomCode = vi.hoisted(() => ({ failure: null as Error | null }));
vi.mock('yjs', async importOriginal => ({
  ...await importOriginal<typeof import('yjs')>(),
  get then() {
    const failure = roomCode.failure;
    return failure ? (_resolve: unknown, reject: (reason: Error) => void) => reject(failure) : undefined;
  },
}));
vi.mock('../collab/config', () => transport);
vi.mock('../auth/authStorage', () => auth);
vi.mock('../api/website', () => website);
vi.mock('../state/logging', () => logging);
vi.mock('y-websocket', () => ({ WebsocketProvider: sockets.FakeProvider }));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

const user: CollabUser = { id: 'user-1', name: 'Ada', color: '#cc3366', role: 'owner' };
const store = getDefaultStore();
const opened = () => sockets.FakeProvider.opened;
// The room documents of the session, as the collaboration unit keeps them.
let docs = new RoomDocs();
const seconds = (ms: number) => Math.floor(ms / 1000);

async function openRoom(workflowId = 'workflow-1') {
  const hook = renderHook(({ id }: { id: string | null }) => useCollab(id, user, docs), { initialProps: { id: workflowId as string | null } });
  await waitFor(() => expect(hook.result.current.room).not.toBeNull());
  return { ...hook, provider: opened()[opened().length - 1] };
}

beforeEach(() => {
  sockets.FakeProvider.opened = [];
  docs = new RoomDocs();
  roomCode.failure = null;
  logging.logError.mockClear();
  transport.COLLAB_TRANSPORT = 'local';
  auth.getToken.mockReset().mockReturnValue('token');
  website.getCollabClientToken.mockReset();
  website.call.mockReset();
  store.set(cloudInviteSessionAtom, null);
});
afterEach(() => vi.useRealTimers());

describe('a room on the local transport', () => {
  it('stays closed without a sign-in token', () => {
    auth.getToken.mockReturnValue(null);
    const { result } = renderHook(() => useCollab('workflow-1', user, docs));
    expect(opened()).toHaveLength(0);
    expect(result.current.room).toBeNull();
    expect(result.current.connecting).toBe(false);
  });

  it('opens the workflow room on the collaboration socket with the session id, and announces the person', async () => {
    const { result, provider } = await openRoom();
    expect(provider.url).toMatch(/\/ws\/collab$/);
    expect(provider.room).toBe('workflow-1');
    expect(provider.params).toEqual({ client: 'y-websocket', token: 'token', session_id: result.current.localSessionId });
    expect(result.current.room).toEqual({ doc: provider.doc, workflowId: 'workflow-1' });
    expect(result.current.connecting).toBe(true);
    expect(result.current.synced).toBe(false);
    expect(getRoster()).toEqual([]);
  });

  it('keeps the same document through a reconnect, and is in sync only while the connection that brought the content is open', async () => {
    const { result, provider } = await openRoom();
    act(() => provider.connect());
    expect(result.current).toMatchObject({ connected: true, connecting: false, synced: true, error: null });
    const room = result.current.room;

    act(() => provider.fail());
    // The room can no longer be seen: what it holds and who is in it may change meanwhile.
    expect(result.current).toMatchObject({ connected: false, connecting: true, synced: false, reconnectAttempt: 1 });
    expect(result.current.error).toBe('collab.connectionError');
    // Every retry reports "connecting": the room on screen is still the one that was open.
    expect(result.current.room).toBe(room);
    expect(opened()).toHaveLength(1);

    act(() => provider.open());
    expect(result.current).toMatchObject({ connected: true, synced: false });
    act(() => provider.answer());
    expect(result.current).toMatchObject({ connected: true, synced: true, error: null, reconnectAttempt: 0 });
    expect(result.current.room).toBe(room);
  });

  it('ends the session when the host closes the socket for this identity', async () => {
    const { result, provider } = await openRoom();
    act(() => provider.emit('connection-close', { code: 4403, reason: '' }));
    expect(result.current).toMatchObject({ connected: false, connecting: false, error: 'collab.connectionForbidden' });
    expect(provider.disconnect).toHaveBeenCalled();
    // Nothing is kept for a room that is no longer this person's.
    expect(result.current.room).toBeNull();
    expect(docs.get('workflow-1')).toBeUndefined();
    expect(provider.doc.isDestroyed).toBe(true);
  });

  it('goes on when the socket is closed for a change of role: no error, the same document, and the next connection is waited for', async () => {
    const { result, provider } = await openRoom();
    act(() => provider.connect());
    const { room } = result.current;
    act(() => provider.close({ code: 4411, reason: 'Your role in this session changed' }));
    expect(result.current).toMatchObject({ connected: false, connecting: true, synced: false, error: null, endedByHost: false });
    expect(provider.shouldConnect).toBe(true);
    expect(provider.disconnect).not.toHaveBeenCalled();
    act(() => provider.connect());
    expect(result.current).toMatchObject({ connected: true, synced: true, error: null });
    expect(result.current.room).toBe(room);
  });

  it('stops when the host ends the session, and says so', async () => {
    const { result, provider } = await openRoom();
    act(() => provider.connect());
    act(() => provider.emit('connection-close', { code: 4410, reason: 'The host ended the session' }));
    expect(result.current).toMatchObject({ connected: false, connecting: false, endedByHost: true, error: null });
    expect(provider.shouldConnect).toBe(false);
  });

  it('never hands out the document of the workflow that was on screen before', async () => {
    const { result, rerender, provider } = await openRoom('workflow-1');
    rerender({ id: 'workflow-2' });
    // In the very render the tab changes, the old room is gone.
    expect(result.current.room).toBeNull();
    await waitFor(() => expect(result.current.room?.workflowId).toBe('workflow-2'));
    expect(provider.destroy).toHaveBeenCalled();
    expect(result.current.room?.doc).not.toBe(provider.doc);
  });

  it('attaches the connection to the document it kept when the workflow is back on screen', async () => {
    const { result, rerender, provider } = await openRoom('workflow-1');
    act(() => provider.connect());
    // What the person did while the connection was down is in that document only.
    act(() => provider.fail());
    provider.doc.getMap('nodes').set('offline', { id: 'offline' });

    rerender({ id: 'workflow-2' });
    await waitFor(() => expect(result.current.room?.workflowId).toBe('workflow-2'));
    expect(provider.destroy).toHaveBeenCalled();
    expect(docs.ids().sort()).toEqual(['workflow-1', 'workflow-2']);

    rerender({ id: 'workflow-1' });
    await waitFor(() => expect(result.current.room?.workflowId).toBe('workflow-1'));
    const back = opened()[opened().length - 1];
    expect(back).not.toBe(provider);
    expect(back.doc).toBe(provider.doc);
    expect(back.doc.getMap('nodes').has('offline')).toBe(true);
    // The new connection has not heard from the room yet.
    expect(result.current.synced).toBe(false);
    act(() => back.connect());
    expect(result.current.synced).toBe(true);
  });

  it('keeps no document of one person for the next', async () => {
    const hook = renderHook(({ person }: { person: string }) => useCollab('workflow-1', user, docs, person), { initialProps: { person: 'ada' } });
    await waitFor(() => expect(hook.result.current.room).not.toBeNull());
    const first = hook.result.current.room!.doc;

    hook.rerender({ person: 'grace' });
    expect(hook.result.current.room).toBeNull();
    await waitFor(() => expect(hook.result.current.room).not.toBeNull());
    expect(hook.result.current.room!.doc).not.toBe(first);
    expect(first.isDestroyed).toBe(true);
  });
});

describe.each(['local', 'cloud'] as const)('who is here, on the %s transport', kind => {
  it('is said on every connection before the provider asks for the room\'s state, with a clock the room has not seen', async () => {
    transport.COLLAB_TRANSPORT = kind;
    website.getCollabClientToken.mockResolvedValue({ room: 'team:workflow-1', token: 'first', host: '', expiresAt: seconds(Date.now() + 3_600_000) });
    const { provider } = await openRoom();
    const { awareness } = provider.options;
    const clock = () => awareness.meta.get(awareness.clientID)!.clock;
    const said: Array<{ who: unknown; clock: number }> = [];
    // The provider sends what this event names over the open socket.
    awareness.on('update', ({ updated }: { updated: number[] }) => {
      if (updated.includes(awareness.clientID)) said.push({ who: awareness.getLocalState()?.user, clock: clock() });
    });

    for (const connection of [1, 2]) {
      const before = clock();
      // The provider emits this and then sends its state request.
      act(() => provider.emit('status', { status: 'connected' }));
      expect(said).toHaveLength(connection);
      expect(said.at(-1)).toMatchObject({ who: { id: 'user-1', name: 'Ada', workflowId: 'workflow-1' } });
      expect(said.at(-1)!.clock).toBeGreaterThan(before);
      act(() => provider.fail());
    }
  });
});

describe('what the app\'s own backend is known to hold of the room\'s document', () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });

  const write = (doc: Y.Doc, id: string) => { doc.getMap('nodes').set(id, { id }); };
  const delivery = () => docs.get('workflow-1')!.delivery;
  /** The state requests the editor itself sent over the socket that is open now. */
  const requests = (provider: { ws: { send: { mock: { calls: Array<[Uint8Array]> } } } | null }) => (
    provider.ws!.send.mock.calls.map(([message]) => Array.from(message))
  );
  const requestOf = (doc: Y.Doc) => Array.from(stateRequest(Y.encodeStateVector(doc)));

  it('is asked for by the editor itself: the provider sends no periodic requests, whose answers nobody could tell apart', async () => {
    const { provider } = await openRoom();
    expect(provider.options.resyncInterval).toBeUndefined();
  });

  it('includes an edit once the state request that follows it within a moment is answered', async () => {
    const { provider } = await openRoom();
    act(() => provider.connect());
    // One request when the room has synced, for what was written before.
    expect(requests(provider)).toEqual([requestOf(provider.doc)]);
    act(() => provider.answer());
    expect(delivery().settled).toBe(true);

    write(provider.doc, 'a');
    write(provider.doc, 'b');
    expect(requests(provider)).toHaveLength(1);
    expect(delivery().settled).toBe(false);
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS);
    // Edits made in quick succession share one request.
    expect(requests(provider)).toHaveLength(2);
    expect(requests(provider)[1]).toEqual(requestOf(provider.doc));
    expect(delivery().settled).toBe(false);
    act(() => provider.ws!.receive(0, 2, 2, 0, 0));
    expect(delivery().settled).toBe(false);
    act(() => provider.answer());
    expect(delivery().settled).toBe(true);

    // The next edit gets a request of its own.
    write(provider.doc, 'c');
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS);
    expect(requests(provider)).toHaveLength(3);
    expect(delivery().settled).toBe(false);
  });

  it('asks for nothing while the room has not synced on this connection, and then at once', async () => {
    const { provider } = await openRoom();
    act(() => provider.open());
    write(provider.doc, 'early');
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS + STATE_REQUEST_INTERVAL_MS);
    expect(requests(provider)).toEqual([]);

    // The first answer is to the provider's own request, which was sent before the edit.
    act(() => provider.answer());
    expect(requests(provider)).toEqual([requestOf(provider.doc)]);
    expect(delivery().settled).toBe(false);
    act(() => provider.answer());
    expect(delivery().settled).toBe(true);
  });

  it('asks every now and then without an edit, as the provider would', async () => {
    const { provider } = await openRoom();
    act(() => provider.connect());
    const before = requests(provider).length;
    await vi.advanceTimersByTimeAsync(3 * STATE_REQUEST_INTERVAL_MS);
    expect(requests(provider)).toHaveLength(before + 3);
  });

  it('does not include an edit made on a line that died, also once the next connection is open, until that one has confirmed it', async () => {
    const { provider } = await openRoom();
    act(() => provider.connect());
    act(() => provider.answer());
    const dead = provider.ws!;
    // The socket still reads connected; the request goes out and is never answered.
    write(provider.doc, 'last-minute');
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS + STATE_REQUEST_INTERVAL_MS);
    expect(dead.send.mock.calls.length).toBeGreaterThan(1);
    expect(delivery().settled).toBe(false);

    act(() => provider.fail());
    expect(provider.ws).not.toBe(dead);
    act(() => provider.connect());
    expect(delivery().settled).toBe(false);
    // An answer that belongs to the old socket says nothing about the new one.
    act(() => dead.receive(0, 1, 2, 0, 0));
    expect(delivery().settled).toBe(false);
    act(() => provider.answer());
    expect(delivery().settled).toBe(true);
  });

  it('stays known while another workflow is on screen, and an edit made there meanwhile waits for the room\'s next answer', async () => {
    const { rerender, provider } = await openRoom('workflow-1');
    act(() => provider.connect());
    write(provider.doc, 'a');
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS);
    act(() => provider.answer());
    act(() => provider.answer());
    expect(delivery().settled).toBe(true);
    const left = provider.ws!;
    const sent = left.send.mock.calls.length;

    rerender({ id: 'workflow-2' });
    await waitFor(() => expect(opened()).toHaveLength(2));
    expect(delivery().settled).toBe(true);
    write(provider.doc, 'away');
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS + STATE_REQUEST_INTERVAL_MS);
    // The connection that was left asks for nothing any more.
    expect(left.send.mock.calls).toHaveLength(sent);
    expect(delivery().settled).toBe(false);

    rerender({ id: 'workflow-1' });
    await waitFor(() => expect(opened()).toHaveLength(3));
    act(() => opened()[2].connect());
    expect(delivery().settled).toBe(false);
    act(() => opened()[2].answer());
    expect(delivery().settled).toBe(true);
  });
});

describe("a room whose code cannot be loaded", () => {
  it('is shown as not open, with the advice to reload, when a file of the editor could not be fetched', async () => {
    roomCode.failure = new TypeError('Failed to fetch dynamically imported module: https://app.example/assets/yjs-4f2a.js');
    const { result } = renderHook(() => useCollab('workflow-1', user, docs));
    expect(result.current.connecting).toBe(true);

    await waitFor(() => expect(result.current.connecting).toBe(false));
    expect(result.current).toMatchObject({ room: null, connected: false, error: 'errorBoundary.loadFailedHint', reconnectAttempt: 0 });
    expect(opened()).toHaveLength(0);
    expect(logging.logError).toHaveBeenCalledWith('collab.load', roomCode.failure);
  });

  it('says the connection failed when the code broke for another reason', async () => {
    roomCode.failure = new Error('Unexpected token');
    const { result } = renderHook(() => useCollab('workflow-1', user, docs));
    await waitFor(() => expect(result.current.error).toBe('collab.connectionError'));
    expect(result.current).toMatchObject({ room: null, connecting: false });
  });

  it('does the same on the cloud transport, after the website gave a token', async () => {
    transport.COLLAB_TRANSPORT = 'cloud';
    website.getCollabClientToken.mockResolvedValueOnce({ room: 'team:workflow-1', token: 'first', host: '', expiresAt: seconds(Date.now() + 3_600_000) });
    roomCode.failure = new TypeError('Failed to fetch dynamically imported module: https://app.example/assets/yjs-4f2a.js');
    const { result } = renderHook(() => useCollab('workflow-1', user, docs));
    await waitFor(() => expect(result.current.error).toBe('errorBoundary.loadFailedHint'));
    expect(result.current.connecting).toBe(false);
    expect(opened()).toHaveLength(0);
  });

  it('says nothing about a room the person has left meanwhile', async () => {
    roomCode.failure = new TypeError('Failed to fetch dynamically imported module: https://app.example/assets/yjs-4f2a.js');
    const { result, rerender } = renderHook(({ id }: { id: string | null }) => useCollab(id, user, docs), { initialProps: { id: 'workflow-1' as string | null } });
    rerender({ id: null });
    await waitFor(() => expect(logging.logError).toHaveBeenCalledWith('collab.load', roomCode.failure));
    expect(result.current).toMatchObject({ room: null, connecting: false, error: null });
  });
});

describe('a room on the cloud transport', () => {
  beforeEach(() => { transport.COLLAB_TRANSPORT = 'cloud'; });
  const minted = (token: string, expiresInMs: number) => ({ room: 'team:workflow-1', token, host: '', expiresAt: seconds(Date.now() + expiresInMs) });

  it('opens with a token the website minted for the team member', async () => {
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { result, provider } = await openRoom();
    expect(provider.url).toBe('wss://rooms.example/editor');
    expect(provider.room).toBe('team:workflow-1');
    expect(provider.params).toEqual({ token: 'first', session_id: result.current.localSessionId });
  });

  it('asks for the room of the protocol this editor speaks', async () => {
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    await openRoom();
    expect(website.getCollabClientToken).toHaveBeenCalledWith('workflow-1');
  });

  // The website can answer another room for one workflow: it was rolled back
  // to a build from before room protocols while this page was open, or forward
  // again. A token opens only the room it names, so renewals would go on asking
  // for tokens that never fit.
  it('meets the other room afresh when a renewal names another one than the open connection is in', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { result, provider } = await openRoom();
    act(() => provider.connect());
    const doc = result.current.room?.doc;

    vi.setSystemTime(Date.now() + 2 * 3_600_000);
    website.getCollabClientToken.mockResolvedValue({ ...minted('second', 3_600_000), room: 'team:workflow-1_p3' });
    await act(async () => { provider.fail(); await Promise.resolve(); });

    await waitFor(() => expect(opened()).toHaveLength(2));
    expect(provider.disconnect).toHaveBeenCalled();
    expect(opened()[1].doc).not.toBe(doc);
    expect(docs.get('workflow-1')?.doc).toBe(opened()[1].doc);
  });

  it('keeps the connection when a renewal names the room it is in', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { provider } = await openRoom();
    act(() => provider.connect());
    vi.setSystemTime(Date.now() + 2 * 3_600_000);
    website.getCollabClientToken.mockResolvedValueOnce(minted('second', 3_600_000));
    await act(async () => { provider.fail(); await Promise.resolve(); });
    await waitFor(() => expect(provider.params.token).toBe('second'));
    expect(opened()).toHaveLength(1);
  });

  // No cloud room confirms anything, so what can be said is only that the
  // room's content arrived after the last write and the room has spoken since.
  it('counts what was written while no connection had the room\'s content as not sent', async () => {
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { provider } = await openRoom();
    const delivery = docs.get('workflow-1')!.delivery;
    provider.doc.getMap('nodes').set('offline', { id: 'offline' });
    expect(delivery.unsent).toBe(true);

    act(() => provider.connect());
    expect(delivery.unsent).toBe(false);
    // Arrived, and the room has said nothing since: not carried yet.
    expect(delivery.carried).toBe(false);
    act(() => provider.answer());
    expect(delivery.carried).toBe(true);

    provider.doc.getMap('nodes').set('typed', { id: 'typed' });
    act(() => provider.emit('connection-close', null));
    expect(delivery.unsent).toBe(true);
  });

  it('counts what it wrote as not sent when its tab leaves the screen, whose close event nothing hears', async () => {
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { provider, unmount } = await openRoom();
    act(() => provider.connect());
    act(() => provider.answer());
    const delivery = docs.get('workflow-1')!.delivery;
    provider.doc.getMap('nodes').set('typed', { id: 'typed' });
    expect(delivery.unsent).toBe(false);

    unmount();
    expect(delivery.unsent).toBe(true);
  });

  it('is not in sync by an answer meant for somebody else, which a cloud room may send to everyone, while the content is missing', async () => {
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { result, provider } = await openRoom();
    const room = new Y.Doc();
    room.getMap('nodes').set('a', { id: 'a' });
    act(() => provider.open(stateRequest(Y.encodeStateVector(room))));
    act(() => provider.answer());
    expect(provider.synced).toBe(true);
    expect(result.current).toMatchObject({ connected: true, synced: false });

    Y.applyUpdate(provider.doc, Y.encodeStateAsUpdate(room), provider);
    act(() => provider.answer());
    expect(result.current.synced).toBe(true);
  });

  it('leaves the periodic state request to the provider and draws nothing about its edits from the answers, which a cloud room may send to every socket', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { provider } = await openRoom();
    expect(provider.options.resyncInterval).toBe(10_000);
    act(() => provider.connect());
    provider.doc.getMap('nodes').set('a', { id: 'a' });
    await vi.advanceTimersByTimeAsync(CONFIRM_EDIT_AFTER_MS + STATE_REQUEST_INTERVAL_MS);
    act(() => provider.answer());
    expect(provider.ws!.send).not.toHaveBeenCalled();
    expect(docs.get('workflow-1')!.delivery.settled).toBe(false);
    // The one listener there looks for the room's content.
    expect(provider.ws!.listeners).toHaveLength(1);
  });

  it('gets a new token before the old one expires, without touching the open connection', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { provider } = await openRoom();
    act(() => provider.connect());

    website.getCollabClientToken.mockResolvedValueOnce(minted('second', 2 * 3_600_000));
    await act(async () => { await vi.advanceTimersByTimeAsync(3_600_000 - TOKEN_RENEW_BEFORE_MS + 1000); });
    expect(provider.params.token).toBe('second');
    expect(provider.disconnect).not.toHaveBeenCalled();
    expect(opened()).toHaveLength(1);
  });

  it('reconnects a session older than its token with a fresh one', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { result, provider } = await openRoom();
    act(() => provider.connect());
    const room = result.current.room;

    // The computer slept past the token's life: no timer ran, the socket is gone
    // and the room refuses the old token before the socket opens.
    vi.setSystemTime(Date.now() + 2 * 3_600_000);
    website.getCollabClientToken.mockResolvedValueOnce(minted('fresh', 3_600_000));
    await act(async () => { provider.fail(); await Promise.resolve(); });
    await waitFor(() => expect(provider.params.token).toBe('fresh'));

    act(() => provider.connect());
    expect(result.current).toMatchObject({ connected: true, error: null });
    expect(result.current.room).toBe(room);
  });

  it('does not ask for a token again when the one in hand is new and the network is merely down', async () => {
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { provider } = await openRoom();
    await act(async () => { provider.fail(); provider.fail(); await Promise.resolve(); });
    expect(website.getCollabClientToken).toHaveBeenCalledTimes(1);
  });

  it('calls the session over once the website keeps refusing a new token and the room cannot be reached', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { result, provider } = await openRoom();
    act(() => provider.connect());
    vi.setSystemTime(Date.now() + 2 * 3_600_000);
    website.getCollabClientToken.mockRejectedValue(new website.WebsiteApiError('Workflow not found', 404));

    for (let attempt = 1; attempt < MAX_REFUSED_RENEWALS; attempt += 1) {
      await act(async () => { provider.fail(); await Promise.resolve(); await Promise.resolve(); });
      expect(result.current.connecting).toBe(true);
    }
    await act(async () => { provider.fail(); await Promise.resolve(); await Promise.resolve(); });
    await waitFor(() => expect(result.current.error).toBe('collab.connectionUnauthorized'));
    expect(result.current).toMatchObject({ connected: false, connecting: false });
    expect(provider.shouldConnect).toBe(false);
  });

  it('asks for the room again once the browser is back online, when it could not be asked offline', async () => {
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    website.getCollabClientToken.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    const { result } = renderHook(() => useCollab('workflow-1', user, docs));
    await waitFor(() => expect(result.current.error).toBe('collab.connectionError'));
    // Not given up on: the badge reads "offline", not a refusal.
    expect(result.current.connecting).toBe(true);
    expect(opened()).toHaveLength(0);

    online.mockReturnValue(true);
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    act(() => { window.dispatchEvent(new Event('online')); });
    await waitFor(() => expect(result.current.room).not.toBeNull());
    expect(website.getCollabClientToken).toHaveBeenCalledTimes(2);
    online.mockRestore();
  });

  it('keeps trying when a new token could not be fetched because the website is unreachable', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    website.getCollabClientToken.mockResolvedValueOnce(minted('first', 3_600_000));
    const { result, provider } = await openRoom();
    vi.setSystemTime(Date.now() + 2 * 3_600_000);
    website.getCollabClientToken.mockRejectedValue(new TypeError('Failed to fetch'));
    for (let attempt = 0; attempt < MAX_REFUSED_RENEWALS + 2; attempt += 1) {
      await act(async () => { provider.fail(); await Promise.resolve(); await Promise.resolve(); });
    }
    expect(result.current.connecting).toBe(true);
    expect(provider.shouldConnect).toBe(true);
  });

  describe('for a guest of a share link', () => {
    const guest = (overrides: Partial<CloudInviteSession> = {}): CloudInviteSession => ({
      workflowId: 'workflow-1', member: false, role: 'editor', identity: { name: 'Guest', kind: 'guest' },
      room: 'team:workflow-1', roomToken: 'guest-token', roomHost: 'guests.example', roomExpiresAt: Date.now() + 3_600_000,
      renewalToken: 'bns_first', rowRevision: null, name: 'Guest', ...overrides,
    });
    // The website sends the credential under both names until the editor it serves reads the new one.
    const renewed = (token: string, renewalToken: string) => ({
      room: 'team:workflow-1', token, host: 'guests.example', expiresAt: seconds(Date.now() + 3_600_000),
      renewalToken, runToken: renewalToken,
    });

    it('opens with the room access the invitation gave', async () => {
      store.set(cloudInviteSessionAtom, guest());
      const { provider } = await openRoom();
      expect(provider.url).toBe('wss://guests.example/editor');
      expect(provider.params.token).toBe('guest-token');
      expect(website.getCollabClientToken).not.toHaveBeenCalled();
    });

    it('renews with the invitation session and keeps the credential for the renewal after it', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      store.set(cloudInviteSessionAtom, guest());
      const { result, provider } = await openRoom();
      act(() => provider.connect());
      const room = result.current.room;

      vi.setSystemTime(Date.now() + 2 * 3_600_000);
      website.call.mockResolvedValueOnce(renewed('guest-token-2', 'bns_second'));
      await act(async () => { provider.fail(); await Promise.resolve(); });
      await waitFor(() => expect(provider.params.token).toBe('guest-token-2'));
      expect(website.call).toHaveBeenCalledWith('/collab/token', expect.objectContaining({
        method: 'POST', headers: { Authorization: 'Bearer bns_first' },
      }));
      expect(store.get(cloudInviteSessionAtom)).toMatchObject({ roomToken: 'guest-token-2', renewalToken: 'bns_second' });
      // The renewed session does not open another room.
      expect(result.current.room).toBe(room);
      expect(opened()).toHaveLength(1);

      vi.setSystemTime(Date.now() + 2 * 3_600_000);
      website.call.mockResolvedValueOnce(renewed('guest-token-3', 'bns_third'));
      await act(async () => { provider.fail(); await Promise.resolve(); });
      await waitFor(() => expect(provider.params.token).toBe('guest-token-3'));
      expect(website.call).toHaveBeenLastCalledWith('/collab/token', expect.objectContaining({
        headers: { Authorization: 'Bearer bns_second' },
      }));
    });

    it('takes the credential from a website that sends it under its old name only', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      store.set(cloudInviteSessionAtom, guest());
      const { provider } = await openRoom();
      act(() => provider.connect());
      vi.setSystemTime(Date.now() + 2 * 3_600_000);
      const { renewalToken: _renamed, ...older } = renewed('guest-token-2', 'bns_second');
      website.call.mockResolvedValueOnce(older);
      await act(async () => { provider.fail(); await Promise.resolve(); });
      await waitFor(() => expect(provider.params.token).toBe('guest-token-2'));
      expect(store.get(cloudInviteSessionAtom)?.renewalToken).toBe('bns_second');
    });

    it('shows the session as ended when the invitation was revoked or the website cannot renew it', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      store.set(cloudInviteSessionAtom, guest());
      const { result, provider } = await openRoom();
      vi.setSystemTime(Date.now() + 2 * 3_600_000);
      website.call.mockRejectedValue(new website.WebsiteApiError('Invite not found', 404));
      for (let attempt = 0; attempt < MAX_REFUSED_RENEWALS; attempt += 1) {
        await act(async () => { provider.fail(); await Promise.resolve(); await Promise.resolve(); });
      }
      await waitFor(() => expect(result.current.error).toBe('collab.connectionSessionEnded'));
      expect(result.current.connecting).toBe(false);
      expect(store.get(cloudInviteSessionAtom)?.renewalToken).toBe('bns_first');
    });

    it("renews at once when the invitation's room token has already run out", async () => {
      store.set(cloudInviteSessionAtom, guest({ roomExpiresAt: Date.now() - 1000 }));
      website.call.mockResolvedValueOnce(renewed('guest-token-2', 'bns_second'));
      const { provider } = await openRoom();
      expect(provider.params.token).toBe('guest-token-2');
    });
  });
});

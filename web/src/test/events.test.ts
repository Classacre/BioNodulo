import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { closeEvents, connectEvents, onEvent, retryEvents } from '../api/events';
import { connectionStatusAtom } from '../state/runs';
import { FakeWebSocket, installFakeWebSocket } from './helpers/fakeWebSocket';

const auth = vi.hoisted(() => ({ refreshToken: vi.fn() }));
vi.mock('../auth/authStorage', () => ({ refreshToken: auth.refreshToken }));

const status = () => getDefaultStore().get(connectionStatusAtom);

describe('event socket', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    installFakeWebSocket();
    auth.refreshToken.mockReset().mockResolvedValue('fresh');
  });

  afterEach(() => {
    closeEvents();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('builds the URL, with the current token, for every connection attempt', () => {
    let token = 'first';
    const getUrl = vi.fn(() => `ws://host/ws?token=${token}`);
    connectEvents(getUrl);
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected' });
    token = 'second';
    FakeWebSocket.latest().drop();
    vi.advanceTimersByTime(1_000);
    expect(getUrl).toHaveBeenCalledTimes(2);
    expect(FakeWebSocket.instances.map(socket => socket.url)).toEqual(['ws://host/ws?token=first', 'ws://host/ws?token=second']);
  });

  it('delivers parsed frames and skips frames that are not JSON', () => {
    const received: unknown[] = [];
    const stop = onEvent(data => received.push(data));
    connectEvents(() => 'ws://host/ws');
    const socket = FakeWebSocket.latest();
    socket.open();
    socket.onmessage?.({ data: 'not json' });
    socket.send({ type: 'log', data: { message: 'hello' } });
    stop();
    socket.send({ type: 'log', data: { message: 'after unsubscribe' } });
    expect(received).toEqual([{ type: 'log', data: { message: 'hello' } }]);
  });

  it('refreshes the token after 4401 and retries once, then stays closed', async () => {
    const getUrl = vi.fn(() => 'ws://host/ws');
    connectEvents(getUrl);
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().drop(4401);
    expect(auth.refreshToken).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(2));
    expect(status()).toBe('reconnecting');

    FakeWebSocket.latest().open();
    FakeWebSocket.latest().drop(4401);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(auth.refreshToken).toHaveBeenCalledTimes(1);
    expect(FakeWebSocket.instances).toHaveLength(2);
    expect(status()).toBe('closed');
  });

  it('opens again on request after it gave up, with the token of now; an open or a closed one is left alone', async () => {
    let token = 'refused';
    connectEvents(() => `ws://host/ws?token=${token}`);
    for (const count of [1, 2]) {
      await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(count));
      FakeWebSocket.latest().open();
      FakeWebSocket.latest().drop(4401);
    }
    await vi.advanceTimersByTimeAsync(60_000);
    expect(status()).toBe('closed');

    token = 'issued';
    retryEvents();
    expect(FakeWebSocket.instances).toHaveLength(3);
    expect(FakeWebSocket.latest().url).toBe('ws://host/ws?token=issued');
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected' });
    expect(status()).toBe('open');

    retryEvents();
    closeEvents();
    retryEvents();
    expect(FakeWebSocket.instances).toHaveLength(3);
  });

  it('allows another token refresh once a stream was authorised', async () => {
    connectEvents(() => 'ws://host/ws');
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().drop(4401);
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(2));
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected' });
    FakeWebSocket.latest().drop(4401);
    await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(3));
    expect(auth.refreshToken).toHaveBeenCalledTimes(2);
  });

  it('does not reconnect after 4403', () => {
    connectEvents(() => 'ws://host/ws');
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().drop(4403);
    vi.advanceTimersByTime(60_000);
    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(status()).toBe('closed');
  });

  it('backs off from 1 s to at most 30 s and resets once frames arrive', () => {
    connectEvents(() => 'ws://host/ws');
    const delays: number[] = [];
    for (let attempt = 0; attempt < 7; attempt += 1) {
      const count = FakeWebSocket.instances.length;
      FakeWebSocket.latest().drop();
      let waited = 0;
      while (FakeWebSocket.instances.length === count) {
        vi.advanceTimersByTime(500);
        waited += 500;
      }
      delays.push(waited);
    }
    expect(delays).toEqual([1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000]);
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected' });
    FakeWebSocket.latest().drop();
    vi.advanceTimersByTime(1_000);
    expect(FakeWebSocket.instances).toHaveLength(9);
  });

  it('ignores a socket from before a reconnect or close', () => {
    const received: unknown[] = [];
    const stop = onEvent(data => received.push(data));
    connectEvents(() => 'ws://host/ws');
    const stale = FakeWebSocket.latest();
    stale.open();
    connectEvents(() => 'ws://host/ws');
    stale.send({ type: 'log' });
    stale.drop();
    vi.advanceTimersByTime(60_000);
    expect(received).toEqual([]);
    expect(FakeWebSocket.instances).toHaveLength(2);
    expect(stale.close).toHaveBeenCalledWith(1000);
    closeEvents();
    expect(status()).toBe('closed');
    stop();
  });

  it('closes a socket that is still connecting only once it opens', () => {
    connectEvents(() => 'ws://host/ws');
    const connecting = FakeWebSocket.latest();
    closeEvents();
    expect(connecting.close).not.toHaveBeenCalled();
    connecting.open();
    expect(connecting.close).toHaveBeenCalledWith(1000);
    expect(status()).toBe('closed');
  });
});

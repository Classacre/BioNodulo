import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useCollab } from '../collab/useCollab';
import type { CollabUser } from '../collab/types';

const authMocks = vi.hoisted(() => ({
  getToken: vi.fn(),
}));

const websocketMocks = vi.hoisted(() => ({
  WebsocketProvider: vi.fn(function WebsocketProvider() {
    return {
      shouldConnect: true,
      wsUnsuccessfulReconnects: 0,
      on: vi.fn(),
      off: vi.fn(),
      disconnect: vi.fn(),
      destroy: vi.fn(),
    };
  }),
}));

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../collab/auth', () => authMocks);
vi.mock('y-websocket', () => websocketMocks);
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  // i18n/index.ts (pulled in transitively) calls i18n.use(initReactI18next),
  // so the mock must provide it or module init throws.
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

const currentUser: CollabUser = {
  id: 'user-1',
  name: 'Ada',
  color: '#cc3366',
  role: 'owner',
};

describe('useCollab', () => {
  beforeEach(() => {
    websocketMocks.WebsocketProvider.mockClear();
    authMocks.getToken.mockReset();
  });

  it('stays disconnected without a local auth token', () => {
    authMocks.getToken.mockReturnValue('');

    const { result } = renderHook(() => useCollab('workflow-1', currentUser));

    expect(websocketMocks.WebsocketProvider).not.toHaveBeenCalled();
    expect(result.current.doc).toBeNull();
    expect(result.current.connecting).toBe(false);
    expect(result.current.activeUsers).toEqual([]);
  });

  it('joins the workflow room on the local collab socket with the session id', async () => {
    authMocks.getToken.mockReturnValue('token');

    const { result } = renderHook(() => useCollab('workflow-1', currentUser));

    await waitFor(() => expect(websocketMocks.WebsocketProvider).toHaveBeenCalledTimes(1));
    const [url, room, , options] = websocketMocks.WebsocketProvider.mock.calls[0] as unknown as [
      string, string, unknown, { params: Record<string, string> },
    ];
    expect(url).toMatch(/\/ws\/collab$/);
    expect(room).toBe('workflow-1');
    expect(options.params).toEqual({
      client: 'y-websocket',
      token: 'token',
      session_id: result.current.localSessionId,
    });
    await waitFor(() => expect(result.current.doc).not.toBeNull());
  });
});

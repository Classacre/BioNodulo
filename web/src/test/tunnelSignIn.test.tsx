// Following a bionodulo://open link to a room on another machine: what that
// machine is sent. The collaboration unit, its dialog, the API client and the
// room connection are the real ones; the network and the socket provider are
// stand-ins that write down everything that leaves this browser.

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiGet, apiPost } from '../api/client';
import { getCollabHost, keepGuest } from '../api/remoteBase';
import { getAuthUser, getToken, registerTokenRefresher, setAuthSession } from '../auth/authStorage';
import UserList from '../collab/UserList';
import { joinFromDeepLink } from '../desktop/deepLinkJoin';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import { collabRequestsAtom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION, requestCollab } from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import { node, workflow } from './helpers/roomHost';
import '../i18n';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const sockets = vi.hoisted(() => ({
  opened: [] as Array<{ url: string; room: string; params: Record<string, string> }>,
  /** What the connection opened last reports to the editor. */
  say: (_event: string, _value: unknown): void => undefined,
}));
vi.mock('y-websocket', () => ({
  WebsocketProvider: class {
    shouldConnect = true;
    wsconnected = false;
    wsUnsuccessfulReconnects = 0;
    ws = null;
    params: Record<string, string>;
    constructor(url: string, room: string, readonly doc: unknown, options: { params: Record<string, string> }) {
      this.params = options.params;
      sockets.opened.push({ url, room, params: options.params });
      const handlers: Array<[string, (value: unknown) => void]> = [];
      this.on = (event, handler) => { handlers.push([event, handler]); };
      sockets.say = (event, value) => handlers.forEach(([name, handler]) => { if (name === event) handler(value); });
    }
    on: (event: string, handler: (value: unknown) => void) => void;
    off() {}
    disconnect() {}
    destroy() {}
  },
}));

const TUNNEL = 'https://anyone.trycloudflare.com';
const LINK = `bionodulo://open?h=${encodeURIComponent(TUNNEL)}&w=room-1&i=tok`;
const ACCOUNT = 'ACCOUNT-ACCESS-TOKEN';
const account = { id: 'user_acct', name: 'Ada', color: '#123456', kind: 'account' as const };
const store = getDefaultStore();

interface Sent { method: string; url: string; authorization: string | null; body: unknown; }
let sent: Sent[] = [];
/** What the host behind the tunnel answers; the app's own backend refuses everyone, as it does an account token it cannot check. */
let host: (request: Sent) => [status: number, body: unknown];
const obliging: typeof host = ({ url }) => {
  if (url.endsWith('/api/auth/token')) return [200, { token: 'GUEST-TOKEN', user_id: 'guest-1', name: 'Grace' }];
  if (url.endsWith('/rooms/join')) return [200, { workflow_id: 'room-1', role: 'editor' }];
  if (url.includes('/shares/')) return [200, { shares: [{ id: 's1', workflow_id: 'room-1', user_id: 'guest-1', role: 'owner' }] }];
  return [200, { users: [] }];
};
const toHost = () => sent.filter(request => request.url.startsWith(TUNNEL));
const everythingSentOut = () => JSON.stringify([toHost(), sockets.opened]);

beforeEach(() => {
  localStorage.clear();
  dismissAllNotifications();
  // As after a start of the app: no host has met this person yet.
  keepGuest(TUNNEL, 'room-1', null);
  sent = [];
  sockets.opened = [];
  host = obliging;
  vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL, init: RequestInit = {}) => {
    const request: Sent = {
      method: init.method ?? 'GET', url: String(url), authorization: new Headers(init.headers).get('Authorization'),
      body: typeof init.body === 'string' ? JSON.parse(init.body) : null,
    };
    sent.push(request);
    const [status, body] = request.url.startsWith(TUNNEL) ? host(request) : [401, { detail: 'Invalid or missing authentication token' }];
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  setAuthSession({ token: ACCOUNT, user: account });
  // A refresh of the account's sign-in succeeds, so a retry would have a token to send.
  registerTokenRefresher(async () => ACCOUNT);
  store.set(cloudConfigAtom, { editorMode: false, user: null } as unknown as CloudConfig);
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, account);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
});
afterEach(() => {
  act(() => dismissCollab());
  registerTokenRefresher(null);
  store.set(cloudConfigAtom, null);
  store.set(authUserAtom, null);
  vi.unstubAllGlobals();
});

function followLink(link = LINK) {
  localStorage.setItem('bionodulo.local.workflows', JSON.stringify({
    workflows: [workflow('mine', 'My analysis', [node('m1')])], activeIndex: 0,
  }));
  const api: { current: Editor | null } = { current: null };
  const view = render(<EditorWithRoom api={api} />);
  act(() => joinFromDeepLink(link));
  return { ...view, api: api as { current: Editor } };
}
async function join(name = 'Grace') {
  fireEvent.change(await screen.findByLabelText('Your name'), { target: { value: name } });
  fireEvent.click(screen.getByRole('button', { name: 'Join' }));
}
/** The sign-in of this browser is what it was before the link. */
function expectStillSignedIn() {
  expect(getToken()).toBe(ACCOUNT);
  expect(getAuthUser()).toEqual(account);
  expect(store.get(authUserAtom)).toEqual(account);
}

describe('a link to a room behind a tunnel, followed by a person who is signed in to their account', () => {
  it('sends that machine nothing before the person has chosen to join under a name', async () => {
    const { unmount } = followLink();
    expect(await screen.findByRole('dialog', { name: 'Join collaboration' })).toBeInTheDocument();
    expect(screen.getByLabelText('Your name')).toHaveValue('Ada');
    expect(sent).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(sent).toEqual([]);
    expectStillSignedIn();
    unmount();
  });

  it('joins with a token of that host, and never sends it the account token: no header, no socket, no list of people', async () => {
    const { api, unmount } = followLink();
    await join();
    await waitFor(() => expect(sockets.opened).toHaveLength(1));

    expect(toHost().slice(0, 2)).toEqual([
      { method: 'POST', url: `${TUNNEL}/api/auth/token`, authorization: null, body: { name: 'Grace', invite_token: 'tok' } },
      { method: 'POST', url: `${TUNNEL}/api/collab/rooms/join`, authorization: 'Bearer GUEST-TOKEN', body: { workflow_id: 'room-1', invite_token: 'tok' } },
    ]);
    expect(sockets.opened[0]).toMatchObject({ url: 'wss://anyone.trycloudflare.com/ws/collab', room: 'room-1', params: { token: 'GUEST-TOKEN' } });

    const people = render(
      <UserList
        users={[
          { session_id: 's-me', user_id: 'guest-1', name: 'Grace', color: '#123456', role: 'owner', workflow_id: 'room-1' },
          { session_id: 's-lin', user_id: 'user-3', name: 'Lin', color: '#0d9488', role: 'viewer', workflow_id: 'room-1' },
        ]}
        currentUserId="guest-1"
        currentWorkflowId="room-1"
      />,
    );
    fireEvent.click(await people.findByTitle('Manage access'));
    fireEvent.click(people.getByRole('menuitem', { name: 'Make editor' }));
    await waitFor(() => expect(toHost().some(request => request.url.endsWith('/api/collab/share'))).toBe(true));
    people.unmount();

    expect(toHost().slice(1).every(request => request.authorization === 'Bearer GUEST-TOKEN')).toBe(true);
    expect(everythingSentOut()).not.toContain(ACCOUNT);
    // The app's own requests still carry the account's token, also while the room is open.
    await apiGet('/queue').catch(() => undefined);
    expect(sent.at(-1)).toMatchObject({ url: '/api/queue', authorization: `Bearer ${ACCOUNT}` });

    // The person's other tab is not shown to that machine.
    act(() => api.current.setActiveIndex(0));
    await act(() => new Promise(resolve => setTimeout(resolve, 20)));
    expect(sockets.opened.map(socket => socket.room)).toEqual(['room-1']);

    // Nothing of the guest is stored, and it is gone when the room is left.
    expect(JSON.stringify({ ...localStorage })).not.toContain('GUEST-TOKEN');
    act(() => requestCollab({ type: 'leave' }));
    expect(getCollabHost()).toBeNull();
    expect(JSON.stringify(store.get(collabSessionAtom))).not.toContain('GUEST-TOKEN');
    expectStillSignedIn();
    unmount();
  });

  it('stays signed in, and sends no second request with the account token, when that host answers 401', async () => {
    host = request => (request.url.endsWith('/api/auth/token') ? obliging(request) : [401, { detail: 'Not for you' }]);
    const { unmount } = followLink();
    await join();
    await waitFor(() => expect(getNotificationsSnapshot().map(toast => toast.message)).toContain('Not for you'));
    expect(toHost().map(request => [request.url.slice(TUNNEL.length), request.authorization])).toEqual([
      ['/api/auth/token', null], ['/api/collab/rooms/join', 'Bearer GUEST-TOKEN'],
    ]);
    expectStillSignedIn();
    expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
    expect(getCollabHost()).toBeNull();
    unmount();
  });

  it.each([
    ['refuses to say', 401, { detail: 'Not for you' }, 'editor'],
    ['calls them the owner', 200, { workflow_id: 'room-1', role: 'owner' }, 'editor'],
    ['has made them a viewer', 200, { workflow_id: 'room-1', role: 'viewer' }, 'viewer'],
  ])('asks that host for the role at a connection, with its own guest token and without the invitation; it %s', async (_case, status, body, role) => {
    const { unmount } = followLink();
    await join();
    await waitFor(() => expect(sockets.opened).toHaveLength(1));
    await waitFor(() => expect(store.get(collabSessionAtom).status).toBe('active'));
    sent = [];
    host = request => (request.url.endsWith('/rooms/join') ? [status, body] : obliging(request));
    act(() => sockets.say('status', { status: 'connected' }));
    await waitFor(() => expect(toHost().some(request => request.url.endsWith('/rooms/join'))).toBe(true));
    await act(() => new Promise(resolve => setTimeout(resolve, 50)));

    expect(sent.filter(request => request.url.endsWith('/rooms/join'))).toEqual([
      { method: 'POST', url: `${TUNNEL}/api/collab/rooms/join`, authorization: 'Bearer GUEST-TOKEN', body: { workflow_id: 'room-1', invite_token: null } },
    ]);
    // The session is still a guest's in that host's room, and nobody is asked to sign in.
    expect(store.get(collabSessionAtom)).toMatchObject({ status: 'active', pending: null, joined: { workflowId: 'room-1', role } });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(everythingSentOut()).not.toContain(ACCOUNT);
    expectStillSignedIn();
    unmount();
  });

  it("shows in the dialog the host's reason for giving no token, and keeps the sign-in", async () => {
    host = () => [401, { detail: 'A valid collaboration invite is required' }];
    const { unmount } = followLink();
    await join();
    expect(await screen.findByRole('alert')).toHaveTextContent('Auth failed (401): A valid collaboration invite is required');
    expect(toHost()).toHaveLength(1);
    expect(everythingSentOut()).not.toContain(ACCOUNT);
    expectStillSignedIn();
    unmount();
  });
});

describe('a link that is opened again while the app runs', () => {
  /** What the host is asked for on the way in; who is there is asked again and again. */
  const requested = () => toHost().filter(request => !request.url.endsWith('/presence')).map(request => [request.url.slice(TUNNEL.length), request.authorization]);
  /** The person joins the room, leaves it, and opens this link. */
  async function joinedAndLeft(link = LINK) {
    const { unmount } = followLink();
    await join();
    await waitFor(() => expect(sockets.opened).toHaveLength(1));
    act(() => requestCollab({ type: 'leave' }));
    sent = [];
    act(() => joinFromDeepLink(link));
    await screen.findByRole('dialog', { name: 'Join collaboration' });
    return unmount;
  }
  const agree = () => fireEvent.click(screen.getByRole('button', { name: 'Join' }));

  it('joins as the person the host knows already: no new token, no name, and nothing sent before they agree', async () => {
    const unmount = await joinedAndLeft();
    expect(screen.getByText('You join as Grace, as before.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Your name')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Use a guest name' })).toBeNull();
    expect(sent).toEqual([]);
    // The host made them a viewer meanwhile.
    host = request => (request.url.endsWith('/rooms/join') ? [200, { workflow_id: 'room-1', role: 'viewer' }] : obliging(request));
    agree();
    await waitFor(() => expect(sockets.opened).toHaveLength(2));
    expect(requested()).toEqual([['/api/collab/rooms/join', 'Bearer GUEST-TOKEN']]);
    expect(sockets.opened[1].params).toMatchObject({ token: 'GUEST-TOKEN' });
    expect(store.get(collabSessionAtom)).toMatchObject({ status: 'active', joined: { workflowId: 'room-1', role: 'viewer' } });
    expect(JSON.stringify({ ...localStorage })).not.toContain('GUEST-TOKEN');
    expectStillSignedIn();
    unmount();
  });

  it('does the same without leaving the room first', async () => {
    const { unmount } = followLink();
    await join();
    await waitFor(() => expect(sockets.opened).toHaveLength(1));
    sent = [];
    act(() => joinFromDeepLink(LINK));
    await screen.findByText('You join as Grace, as before.');
    agree();
    await waitFor(() => expect(requested()).toEqual([['/api/collab/rooms/join', 'Bearer GUEST-TOKEN']]));
    unmount();
  });

  it.each([
    ['at another address', `bionodulo://open?h=${encodeURIComponent('https://other.trycloudflare.com')}&w=room-1&i=tok`],
    ['to another workflow of that host', `bionodulo://open?h=${encodeURIComponent(TUNNEL)}&w=room-2&i=tok`],
  ])('asks for a name when it is a link %s, which never gets the token', async (_case, other) => {
    const unmount = await joinedAndLeft(other);
    expect(screen.getByLabelText('Your name')).toBeInTheDocument();
    await join('Grace');
    await waitFor(() => expect(sent.length).toBeGreaterThan(0));
    expect(sent[0]).toMatchObject({ authorization: null, body: { name: 'Grace', invite_token: 'tok' } });
    expect(sent[0].url).toMatch(/\/api\/auth\/token$/);
    expect(JSON.stringify(sent.filter(request => !request.url.startsWith(TUNNEL)))).not.toContain('GUEST-TOKEN');
    unmount();
  });

  it('asks for a name when the host no longer accepts the token, and joins with the new one', async () => {
    const unmount = await joinedAndLeft();
    host = request => {
      if (request.url.endsWith('/api/auth/token')) return [200, { token: 'SECOND-TOKEN', user_id: 'guest-2', name: 'Grace' }];
      return request.authorization === 'Bearer GUEST-TOKEN' ? [401, { detail: 'Not for you' }] : obliging(request);
    };
    agree();
    await join('Grace');
    await waitFor(() => expect(sockets.opened).toHaveLength(2));
    expect(requested().slice(0, 3)).toEqual([
      ['/api/collab/rooms/join', 'Bearer GUEST-TOKEN'], ['/api/auth/token', null], ['/api/collab/rooms/join', 'Bearer SECOND-TOKEN'],
    ]);
    expect(getNotificationsSnapshot().filter(toast => toast.tone === 'error')).toEqual([]);
    expectStillSignedIn();
    unmount();
  });

  it('asks for a name once the time of the token is over', async () => {
    const token = `e30.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))}.sig`;
    host = request => (request.url.endsWith('/api/auth/token') ? [200, { token, user_id: 'guest-1', name: 'Grace' }] : obliging(request));
    const now = Date.now();
    const clock = vi.spyOn(Date, 'now');
    const { unmount } = followLink();
    await join();
    await waitFor(() => expect(sockets.opened).toHaveLength(1));
    act(() => requestCollab({ type: 'leave' }));
    clock.mockImplementation(() => now + 3601_000);
    act(() => joinFromDeepLink(LINK));
    expect(await screen.findByLabelText('Your name')).toBeInTheDocument();
    clock.mockRestore();
    unmount();
  });

  it('is no way back in for somebody the host removed: they stay who they are, and read why', async () => {
    const unmount = await joinedAndLeft();
    host = request => (request.url.endsWith('/rooms/join') ? [403, { detail: 'The host removed your access to this room' }] : obliging(request));
    agree();
    await waitFor(() => expect(getNotificationsSnapshot().map(toast => toast.message)).toContain('The host removed your access to this room'));
    act(() => joinFromDeepLink(LINK));
    expect(await screen.findByText('You join as Grace, as before.')).toBeInTheDocument();
    expect(requested()).toEqual([['/api/collab/rooms/join', 'Bearer GUEST-TOKEN']]);
    unmount();
  });
});

it.each([
  ['names no host', 'bionodulo://open?w=wf'],
  ['names a host that is not a quick tunnel', 'bionodulo://open?h=https://evil.com&w=wf&i=x'],
])('a link that %s sends nothing, to the own backend neither, and leaves the person signed in', async (_case, link) => {
  const { api, unmount } = followLink(link);
  await waitFor(() => expect(getNotificationsSnapshot().map(toast => toast.title)).toEqual(['Invalid collaboration link']));
  // Time for a join, its 401 and the recovery from it, had one been started.
  await act(() => new Promise(resolve => setTimeout(resolve, 50)));
  expect(sent).toEqual([]);
  expect(sockets.opened).toEqual([]);
  expectStillSignedIn();
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
  expect(api.current.workflows.map(open => open.id)).toEqual(['mine']);
  unmount();
});

it('a request to the own backend that is retried after the room at a tunnel opened stays with the own backend', async () => {
  const answers = [401, 200];
  let opened = () => {};
  const waiting = new Promise<void>(resolve => { opened = resolve; });
  registerTokenRefresher(async () => { await waiting; return ACCOUNT; });
  vi.mocked(fetch).mockImplementation(async (url, init) => {
    sent.push({ method: 'POST', url: String(url), authorization: new Headers(init?.headers).get('Authorization'), body: null });
    return new Response('{}', { status: answers.shift() });
  });
  const request = apiPost('/api/collab/share', {});
  const { setCollabHost } = await import('../api/remoteBase');
  setCollabHost({ base: TUNNEL, guest: { token: 'GUEST-TOKEN', user: account } });
  opened();
  await request;
  expect(sent.map(one => [one.url, one.authorization])).toEqual([
    ['/api/collab/share', `Bearer ${ACCOUNT}`], ['/api/collab/share', `Bearer ${ACCOUNT}`],
  ]);
});

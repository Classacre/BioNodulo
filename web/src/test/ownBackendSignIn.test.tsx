// Two parties issue a sign-in: the website (the cloud account) and the app's
// own backend, which cannot check the account's token and gives the person a
// name instead. Neither ends or replaces the other's. The collaboration unit,
// its dialog, the API client, the event socket and the desktop sign-in are the
// real ones; the network and the socket providers are stand-ins that write
// down what is sent, and with whose token.

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { streamAIChat } from '../api/aiChat';
import { apiPost } from '../api/client';
import { getCollabHost } from '../api/remoteBase';
import { useBootSequence } from '../app/useBootSequence';
import { cloudAccount, getAuthUser, getToken, ownSession, setAuthSession } from '../auth/authStorage';
import { useEditorIdentity } from '../auth/identity';
import CollabBadge from '../collab/CollabBadge';
import { applyTokens, signOutOAuth } from '../hooks/cloud/desktopOAuth';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import { collabRequestsAtom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION, requestCollab } from '../state/collabSession';
import { connectionStatusAtom } from '../state/runs';
import { EditorWithRoom } from './helpers/editorWithRoom';
import { FakeWebSocket } from './helpers/fakeWebSocket';
import { node, workflow } from './helpers/roomHost';
import '../i18n';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const rooms = vi.hoisted(() => ({ opened: [] as Array<{ url: string; room: string; token: string }> }));
vi.mock('y-websocket', () => ({
  WebsocketProvider: class {
    shouldConnect = true;
    wsconnected = false;
    wsUnsuccessfulReconnects = 0;
    ws = null;
    params: Record<string, string>;
    constructor(url: string, room: string, readonly doc: unknown, options: { params: Record<string, string> }) {
      this.params = options.params;
      rooms.opened.push({ url, room, token: options.params.token });
    }
    on() {}
    off() {}
    disconnect() {}
    destroy() {}
  },
}));

const TUNNEL = 'https://anyone.trycloudflare.com';
const store = getDefaultStore();
const oauth = { clientId: 'c', authorizeUrl: 'https://a.example', tokenUrl: 'https://t.example' };

const idToken = (sub: string, name: string) => `x.${btoa(JSON.stringify({ sub, name }))}.y`;
/** The desktop app's browser sign-in has answered. */
const signInToCloud = (token = 'ACCOUNT', sub = 'user_ada', name = 'Ada') => applyTokens(oauth, {
  access_token: token, refresh_token: 'refresh', id_token: idToken(sub, name), expires_in: 3600,
});
const ada = () => expect.objectContaining({ id: 'user_ada', name: 'Ada', kind: 'account' });

interface Sent { method: string; path: string; token: string | null; }
let sent: Sent[] = [];
/** The tokens the own backend has issued, and those it takes: the account's only where it knows the account's provider. */
let issued: string[] = [];
let accepted: Set<string>;

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem('bionodulo.local.workflows', JSON.stringify({
    workflows: [workflow('mine', 'My analysis', [node('m1')])], activeIndex: 0,
  }));
  sent = [];
  issued = [];
  accepted = new Set();
  rooms.opened = [];
  vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(url);
    const token = new Headers(init.headers).get('Authorization')?.replace('Bearer ', '') ?? null;
    sent.push({ method: init.method ?? 'GET', path, token });
    const answer = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    if (path.startsWith(TUNNEL)) {
      if (path.endsWith('/auth/token')) return answer(200, { token: 'TUNNEL-GUEST', user_id: 'guest-1', name: 'Grace' });
      return answer(200, path.endsWith('/rooms/join') ? { workflow_id: 'room-1', role: 'editor' } : { users: [] });
    }
    if (path.endsWith('/auth/token')) {
      const { name } = JSON.parse(String(init.body)) as { name: string };
      issued.push(`OWN-${issued.length + 1}`);
      accepted.add(issued.at(-1)!);
      return answer(200, { token: issued.at(-1), user_id: `u_${issued.length}`, name });
    }
    if (!token || !accepted.has(token)) return answer(401, { detail: 'Invalid or missing authentication token' });
    if (path.endsWith('/auth/me')) return answer(200, { user_id: 'u_me', name: 'As the backend knows them' });
    if (path.endsWith('/collab/rooms')) return answer(200, { workflow_id: 'mine', invite_token: 'inv', role: 'owner', public_url: 'https://mine.trycloudflare.com' });
    if (path.endsWith('/rooms/join')) return answer(200, { workflow_id: 'room-1', role: 'editor' });
    if (path.includes('/shares/')) return answer(200, { shares: [{ id: 's1', workflow_id: 'mine', user_id: `u_${issued.length}`, role: 'owner' }] });
    return answer(200, { users: [] });
  }));
  store.set(cloudConfigAtom, { editorMode: false, user: null } as unknown as CloudConfig);
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, null);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
});
afterEach(() => {
  act(() => {
    dismissCollab();
    signOutOAuth();
    store.set(cloudConfigAtom, null);
  });
  vi.unstubAllGlobals();
});

const status = () => store.get(collabSessionAtom).status;
const creates = () => sent.filter(request => request.method === 'POST' && request.path.endsWith('/api/collab/rooms')).map(request => request.token);
const joins = () => sent.filter(request => request.path.endsWith('/rooms/join')).map(request => request.token);
/** Long enough for whatever would repeat by itself to have done so. */
const settle = (milliseconds = 250) => act(() => new Promise(resolve => setTimeout(resolve, milliseconds)));
const editor = () => render(<EditorWithRoom api={{ current: null }} />);
const createLink = () => act(() => requestCollab({ type: 'create' }));
const joinRoom = () => act(() => requestCollab({ type: 'join', target: { workflowId: 'room-1', inviteToken: 'inv' } }));
const nameField = () => screen.findByLabelText('Your name');
async function giveName(name: string, button: 'Create link' | 'Join' = 'Create link') {
  fireEvent.change(await nameField(), { target: { value: name } });
  fireEvent.click(screen.getByRole('button', { name: button }));
}
const inSession = (sockets = 1) => waitFor(() => {
  expect(status()).toBe('active');
  expect(rooms.opened).toHaveLength(sockets);
});
/** The token a run started now is sent with. */
async function runToken() {
  await act(async () => { await apiPost('/api/runs', {}).catch(() => undefined); });
  return sent.at(-1)!.token;
}
/** The cloud account is what it was: nothing of a session on the own backend touches it. */
function expectSignedInAsAda() {
  expect(getToken()).toBe('ACCOUNT');
  expect(getAuthUser()).toEqual(ada());
  expect(store.get(authUserAtom)).toEqual(ada());
}

describe('a person signed in to the cloud, on a backend that cannot check their account', () => {
  it('stays signed in through "Create link", and everything of the session goes under the name they give', async () => {
    signInToCloud();
    editor();
    createLink();
    expect(await screen.findByRole('dialog', { name: 'Create collaboration link' })).toBeInTheDocument();
    expect(await nameField()).toHaveValue('Ada');
    expectSignedInAsAda();
    // The account was tried once; nothing repeats while the name is asked.
    await settle();
    expect(creates()).toEqual(['ACCOUNT']);

    sent = [];
    await giveName('Grace');
    await inSession();
    expect(screen.queryByLabelText('Your name')).not.toBeInTheDocument();
    expectSignedInAsAda();
    expect(creates()).toEqual(['OWN-1']);
    expect(rooms.opened).toEqual([expect.objectContaining({ room: 'mine', token: 'OWN-1' })]);
    await waitFor(() => expect(sent.some(request => request.path.endsWith('/collab/presence'))).toBe(true));
    expect(await runToken()).toBe('OWN-1');
    expect(sent.filter(request => !request.path.endsWith('/auth/token')).every(request => request.token === 'OWN-1')).toBe(true);

    act(() => requestCollab({ type: 'leave' }));
    expectSignedInAsAda();
  });

  it('stays signed in through a join on the own backend', async () => {
    signInToCloud();
    editor();
    joinRoom();
    expect(await screen.findByRole('dialog', { name: 'Join collaboration' })).toBeInTheDocument();
    expect(await nameField()).toHaveValue('Ada');
    expectSignedInAsAda();
    await giveName('Grace', 'Join');
    await inSession();
    expect(joins()).toEqual(['ACCOUNT', 'OWN-1']);
    expect(rooms.opened).toEqual([expect.objectContaining({ room: 'room-1', token: 'OWN-1' })]);
    expectSignedInAsAda();
  });

  it('still has the hosted assistant, which the backend asks with the account it is sent', async () => {
    signInToCloud();
    editor();
    createLink();
    await giveName('Grace');
    await inSession();
    const ask = async () => {
      await streamAIChat({ message: 'hello' }, () => undefined).catch(() => undefined);
      return sent.at(-1);
    };
    expect(await ask()).toEqual({ method: 'POST', path: '/api/ai/chat/stream', token: 'ACCOUNT' });
    act(() => requestCollab({ type: 'leave' }));
    expect(await ask()).toMatchObject({ token: 'ACCOUNT' });
    expect(await runToken()).toBe('OWN-1');
  });

  it('is not asked again within the life of what the backend issued', async () => {
    signInToCloud();
    editor();
    createLink();
    await giveName('Grace');
    await inSession();
    act(() => requestCollab({ type: 'leave' }));
    sent = [];
    createLink();
    await inSession(2);
    expect(screen.queryByLabelText('Your name')).not.toBeInTheDocument();
    expect(creates()).toEqual(['OWN-1']);
    expect(rooms.opened[1].token).toBe('OWN-1');
    expect(issued).toEqual(['OWN-1']);
    expectSignedInAsAda();
  });

  it('stays signed in also right after a start, when the editor has not read the account yet; the own backend is not asked about it', async () => {
    signInToCloud();
    store.set(authUserAtom, null);
    editor();
    createLink();
    expect(await nameField()).toHaveValue('Ada');
    expectSignedInAsAda();
    await giveName('Grace');
    await inSession();
    expect(creates()).toEqual(['ACCOUNT', 'OWN-1']);
    expect(sent.some(request => request.path.endsWith('/auth/me'))).toBe(false);
    expectSignedInAsAda();
  });

  it('loses only what the backend issued when that is refused, and is asked once for each refusal', async () => {
    signInToCloud();
    editor();
    createLink();
    await giveName('Grace');
    await inSession();
    act(() => requestCollab({ type: 'leave' }));

    // The backend started again with another secret.
    accepted.clear();
    sent = [];
    createLink();
    expect(await nameField()).toHaveValue('Ada');
    expect(ownSession()).toBeNull();
    expectSignedInAsAda();
    await settle();
    expect(creates()).toEqual(['OWN-1']);

    // And once more: what it issues now it refuses at once.
    accepted.add = () => accepted;
    await giveName('Grace');
    await waitFor(() => expect(creates()).toEqual(['OWN-1', 'OWN-2']));
    expect(await nameField()).toBeEnabled();
    await settle();
    expect(creates()).toEqual(['OWN-1', 'OWN-2']);
    expect(status()).toBe('authPending');
    expect(ownSession()).toBeNull();
    expectSignedInAsAda();
  });

  it('has no session and is still signed in after closing the dialog', async () => {
    signInToCloud();
    editor();
    createLink();
    await nameField();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await settle();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
    expect(creates()).toEqual(['ACCOUNT']);
    expectSignedInAsAda();
  });

  it('is shown to the others under that name in the session, with the role the backend knows it by, and as themselves afterwards', async () => {
    const names: Record<string, string> = {};
    const Shown = ({ tab }: { tab: string }) => {
      const { id, name } = useEditorIdentity(tab);
      names[tab] = `${name} ${id}`;
      return null;
    };
    signInToCloud();
    render(<><EditorWithRoom api={{ current: null }} /><Shown tab="mine" /><Shown tab="another" /><CollabBadge currentWorkflowId="mine" /></>);
    expect(names).toEqual({ mine: 'Ada user_ada', another: 'Ada user_ada' });
    createLink();
    await giveName('Grace');
    await inSession();
    expect(names).toEqual({ mine: 'Grace u_1', another: 'Grace u_1' });
    fireEvent.click(document.querySelector('.collab-badge')!);
    fireEvent.click(await screen.findByRole('menuitem', { name: /Active users/ }));
    await waitFor(() => expect(document.querySelector('.collab-user-row')).toHaveTextContent(/Grace.*Admin/));
    act(() => requestCollab({ type: 'leave' }));
    expect(names).toEqual({ mine: 'Ada user_ada', another: 'Ada user_ada' });
  });

  it('gets the run events again after giving a name, when the backend had refused the socket meanwhile', async () => {
    FakeWebSocket.instances = [];
    vi.stubGlobal('WebSocket', FakeWebSocket);
    const tokenOf = (socket: FakeWebSocket) => new URL(socket.url).searchParams.get('token');
    /** The backend accepts the socket, then takes its token or closes with 4401. */
    const backendAnswers = () => {
      const socket = FakeWebSocket.latest();
      socket.open();
      if (accepted.has(tokenOf(socket)!)) socket.send({ type: 'connected' });
      else socket.drop(4401);
    };
    const Events = () => {
      const user = useAtomValue(authUserAtom);
      useBootSequence({
        settingsReady: true, catalogueLoaded: true, configResolved: true, editorMode: false, cloudRestored: true,
        hostFeaturesEnabled: true, authUserId: user?.id, t: ((key: string) => key) as never,
      });
      return null;
    };
    signInToCloud();
    render(<><Events /><EditorWithRoom api={{ current: null }} /></>);
    // Nobody is asked for a token before a session is wanted.
    act(() => { FakeWebSocket.latest().open(); FakeWebSocket.latest().send({ type: 'connected' }); });
    createLink();
    await nameField();
    act(() => FakeWebSocket.latest().drop());
    await waitFor(() => expect(FakeWebSocket.instances).toHaveLength(2), { timeout: 3000 });
    act(backendAnswers);
    await waitFor(() => expect(FakeWebSocket.instances).toHaveLength(3));
    act(backendAnswers);
    await waitFor(() => expect(store.get(connectionStatusAtom)).toBe('closed'));

    await giveName('Grace');
    await inSession();
    expect(FakeWebSocket.instances.map(tokenOf)).toEqual(['ACCOUNT', 'ACCOUNT', 'ACCOUNT', 'OWN-1']);
    act(backendAnswers);
    expect(store.get(connectionStatusAtom)).toBe('open');
  });

  it('finds the account\'s name in the field for a room at a tunnel too, also right after a start', async () => {
    signInToCloud();
    store.set(authUserAtom, null);
    editor();
    act(() => requestCollab({ type: 'join', target: { workflowId: 'room-1', inviteToken: 'inv', host: { base: TUNNEL, guest: null } } }));
    expect(await nameField()).toHaveValue('Ada');
    expect(sent).toEqual([]);
  });

  it('is asked once for a room of their own while a session at a tunnel is open', async () => {
    signInToCloud();
    editor();
    act(() => requestCollab({ type: 'join', target: { workflowId: 'room-1', inviteToken: 'inv', host: { base: TUNNEL, guest: null } } }));
    await giveName('Grace', 'Join');
    await inSession();
    expect(getCollabHost()?.base).toBe(TUNNEL);
    sent = [];
    createLink();
    expect(await screen.findByRole('dialog', { name: 'Create collaboration link' })).toBeInTheDocument();
    await settle();
    expect(creates()).toEqual(['ACCOUNT']);
    expect(screen.getByRole('dialog', { name: 'Create collaboration link' })).toBeInTheDocument();
    expectSignedInAsAda();
  });
});

describe('signing in to the cloud, and out of it', () => {
  it('during a session of a person without an account, leaves the session under the name they gave', async () => {
    editor();
    createLink();
    await giveName('Bob');
    await inSession();
    act(() => { signInToCloud(); });
    expectSignedInAsAda();
    await waitFor(() => expect(rooms.opened).toHaveLength(2));
    expect(rooms.opened.map(room => room.token)).toEqual(['OWN-1', 'OWN-1']);
    expect(await runToken()).toBe('OWN-1');
    expect(ownSession()?.user.name).toBe('Bob');
    expect(status()).toBe('active');
  });

  it('out during a session ends the account, and the session goes on under the name they gave', async () => {
    signInToCloud();
    editor();
    createLink();
    await giveName('Grace');
    await inSession();
    act(() => signOutOAuth());
    expect(localStorage.getItem('bionodulo_oauth_refresh')).toBeNull();
    expect(cloudAccount()).toBeNull();
    expect(JSON.stringify({ ...localStorage })).not.toContain('ACCOUNT');
    // What the Account panel shows: a guest of this name, not an account.
    expect(store.get(authUserAtom)).toMatchObject({ id: 'u_1', name: 'Grace', kind: 'guest' });
    await waitFor(() => expect(rooms.opened).toHaveLength(2));
    expect(rooms.opened[1].token).toBe('OWN-1');
    expect(await runToken()).toBe('OWN-1');
    expect(status()).toBe('active');
    expect(screen.queryByLabelText('Your name')).not.toBeInTheDocument();
  });

  it('out without a session leaves nobody, and what was issued beside one account is not used for the next', async () => {
    signInToCloud();
    editor();
    createLink();
    await giveName('Grace');
    await inSession();
    act(() => requestCollab({ type: 'leave' }));
    act(() => signOutOAuth());
    expect([getToken(), getAuthUser(), store.get(authUserAtom), ownSession()]).toEqual([null, null, null, null]);
    expect(await runToken()).toBeNull();

    act(() => { signInToCloud('ACCOUNT-2', 'user_eve', 'Eve'); });
    expect(ownSession()).toBeNull();
    expect(await runToken()).toBe('ACCOUNT-2');
    createLink();
    expect(await nameField()).toHaveValue('Eve');
    expect(creates().at(-1)).toBe('ACCOUNT-2');
  });

  it('in without an id_token, over a guest that was stored, keeps no sign-in of that guest beside it', async () => {
    setAuthSession({ token: 'OLD-GUEST', user: { id: 'u_9', name: 'Old', color: '#123456', kind: 'guest' } });
    applyTokens(oauth, { access_token: 'ACCOUNT', refresh_token: 'refresh', expires_in: 3600 });
    editor();
    createLink();
    // Without an identity the account is stored under "me", which a second such
    // account in this browser would share: the sign-in the own backend issued
    // to the guest before must not be carried over to it.
    expect(await nameField()).toHaveValue('');
    await settle();
    expect(ownSession()).toBeNull();
    expect(creates()).toEqual(['ACCOUNT']);
    expect(getToken()).toBe('ACCOUNT');
    expect(getAuthUser()).toMatchObject({ id: 'me', kind: 'account' });
    expect(localStorage.getItem('bionodulo_oauth_refresh')).toBe('refresh');
  });
});

describe('where nothing changes', () => {
  it('a self-hosted app that accepts the account: no question, and everything goes under the account', async () => {
    signInToCloud();
    accepted.add('ACCOUNT');
    editor();
    createLink();
    await inSession();
    expect(screen.queryByLabelText('Your name')).not.toBeInTheDocument();
    expect(creates()).toEqual(['ACCOUNT']);
    expect(rooms.opened[0].token).toBe('ACCOUNT');
    expect(await runToken()).toBe('ACCOUNT');
    expect(ownSession()).toBeNull();
    expectSignedInAsAda();
  });

  it('a person without an account: a refusal ends the guest sign-in and asks again', async () => {
    editor();
    createLink();
    expect(await nameField()).toHaveValue('');
    expect(creates()).toEqual([]);
    await giveName('Bob');
    await inSession();
    expect(getToken()).toBe('OWN-1');
    expect(getAuthUser()).toMatchObject({ id: 'u_1', name: 'Bob', kind: 'guest' });
    act(() => requestCollab({ type: 'leave' }));
    accepted.clear();
    sent = [];
    createLink();
    await nameField();
    await settle();
    expect([getToken(), getAuthUser(), store.get(authUserAtom)]).toEqual([null, null, null]);
    expect(creates()).toEqual(['OWN-1']);
  });

  describe('the hosted editor', () => {
    beforeEach(() => store.set(cloudConfigAtom, { editorMode: true, user: null } as unknown as CloudConfig));

    it('sends nothing for a stored account the website has not confirmed yet', async () => {
      signInToCloud();
      store.set(authUserAtom, null);
      editor();
      createLink();
      joinRoom();
      await settle();
      expect(sent).toEqual([]);
      expect(status()).toBe('authPending');
    });

    it('sends one request when that is refused, and none by itself after it', async () => {
      signInToCloud();
      editor();
      createLink();
      await nameField();
      await settle();
      expect(creates()).toEqual(['ACCOUNT']);
      expect(sent).toHaveLength(1);
    });
  });
});

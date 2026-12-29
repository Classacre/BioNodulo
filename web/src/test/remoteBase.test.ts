import { apiGet } from '../api/client';
import { collabHostOf, collabToken, getCollabHost, setCollabHost, type CollabHost } from '../api/remoteBase';
import { configureWebsiteApi, getCloudSession } from '../api/session';
import { setAuthSession, setAuthUser, setToken } from '../auth/authStorage';

const host: CollabHost = {
  base: 'https://x.trycloudflare.com',
  guest: { token: 'guest-token', user: { id: 'guest-1', name: 'Grace', color: '#123456' } },
};
const sentTo = async (path: string, init?: Parameters<typeof apiGet>[1]) => {
  const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 200 }));
  await apiGet(path, init);
  const [url, sent] = fetchSpy.mock.calls[0];
  fetchSpy.mockRestore();
  return [url, new Headers(sent?.headers).get('Authorization')];
};

beforeEach(() => setToken('stored-token'));
afterEach(() => {
  setCollabHost(null);
  localStorage.clear();
});

it('sends only collaboration requests to the host of the open room, with the token that host issued', async () => {
  setCollabHost(host);
  expect(await sentTo('/api/collab/presence')).toEqual(['https://x.trycloudflare.com/api/collab/presence', 'Bearer guest-token']);
  expect(await sentTo('api/collab/audit')).toEqual(['https://x.trycloudflare.com/api/collab/audit', 'Bearer guest-token']);
  expect(await sentTo('/api/config')).toEqual(['/api/config', 'Bearer stored-token']);
  setCollabHost(null);
  expect(getCollabHost()).toBeNull();
  expect(await sentTo('/api/collab/presence')).toEqual(['/api/collab/presence', 'Bearer stored-token']);
});

it('goes where the caller says, whichever room is open', async () => {
  expect(await sentTo('/auth/token', { collabHost: host })).toEqual(['https://x.trycloudflare.com/api/auth/token', 'Bearer guest-token']);
  setCollabHost(host);
  expect(await sentTo('/api/collab/presence', { collabHost: null })).toEqual(['/api/collab/presence', 'Bearer stored-token']);
});

it('has no token for a host that issued none, whoever is signed in here', async () => {
  const unknown = { ...host, guest: null };
  setCollabHost(unknown);
  expect(collabToken()).toBeNull();
  expect(await sentTo('/api/collab/presence')).toEqual(['https://x.trycloudflare.com/api/collab/presence', null]);
  expect(collabToken(null)).toBe('stored-token');
});

it('sends the own backend what it issued itself, and the website the account\'s token', async () => {
  setAuthUser({ id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' });
  setAuthSession({ token: 'own-token', user: { id: 'u_1', name: 'Grace', color: '#123456', kind: 'guest' } });
  expect(collabToken(null)).toBe('own-token');
  expect(await sentTo('/api/runs')).toEqual(['/api/runs', 'Bearer own-token']);
  configureWebsiteApi('https://bionodulo.example/api');
  try {
    expect(await getCloudSession().authHeader()).toEqual({ Authorization: 'Bearer stored-token' });
  } finally {
    configureWebsiteApi(null);
  }
});

it('names the host of the open room for the workflow joined there, and for no other', () => {
  setCollabHost(host, 'room-1');
  expect(collabHostOf('room-1')).toBe(host);
  expect(collabHostOf('mine')).toBeNull();
  expect(collabHostOf(null)).toBeNull();
  setCollabHost(null, 'room-1');
  expect(collabHostOf('room-1')).toBeNull();
  // A host without a word about its workflow is asked about none.
  setCollabHost(host);
  expect(collabHostOf('room-1')).toBeNull();
});

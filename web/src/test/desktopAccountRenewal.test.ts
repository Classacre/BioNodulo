// How long a sign-in of the desktop app lives: it renews itself, an outage
// does not end it, a refusal ends it once and with a message, and two windows
// of the app share it. The API clients and the stored sign-in are the real
// ones; only the network is a stand-in.
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiGet } from '../api/client';
import { configureWebsiteApi } from '../api/session';
import { getCurrentUser, submitCloudRun, WebsiteApiError } from '../api/website';
import { getAuthUser, getToken, setAuthUser, setToken } from '../auth/authStorage';
import { cloudTrouble } from '../features/cloudRuns/accountNotices';
import { applyTokens, initDesktopOAuth, signOutOAuth, type OAuthConfig } from '../hooks/cloud/desktopOAuth';
import { setLanguage } from '../i18n';
import { authUserAtom } from '../state/appAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../features/layout/layoutActions', () => ({ openPanel: vi.fn() }));

const oauth: OAuthConfig = {
  clientId: 'test-client', authorizeUrl: 'https://auth.test/oauth/authorize', tokenUrl: 'https://auth.test/oauth/token',
};
const WEBSITE = 'https://website.test';
const ada = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
const idToken = (sub: string, name: string) => `x.${btoa(JSON.stringify({ sub, name }))}.y`;
const jwt = (name: string, seconds: number) => `${btoa(JSON.stringify({ name }))}.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + seconds }))}.sig`;
const store = getDefaultStore();
const shown = () => store.get(authUserAtom);
const notices = () => getNotificationsSnapshot().map(notice => notice.title);
const REFRESH = 'bionodulo_oauth_refresh';
const EXPIRY = 'bionodulo_oauth_exp';

type Answer = Response | Promise<Response>;
let provider: (refreshToken: string) => Answer;
let website: (token: string | null) => Answer;
/** The renewal tokens the provider was asked with, and the tokens the website was asked with. */
let renewals: string[] = [];
let asked: Array<string | null> = [];

const refusal = (error = 'invalid_grant', status = 400) => Response.json({ error }, { status });
const renewed = (n: number, more: object = {}) => Response.json({ access_token: `access-${n}`, refresh_token: `refresh-${n}`, expires_in: 3600, ...more });
const me = () => Response.json({ success: true, data: { id: 'db-ada', clerkUserId: 'user_ada', name: 'Ada', email: 'ada@example.test', team: null } });
const unauthorized = () => Response.json({ success: false, error: 'Unauthorized' }, { status: 401 });
const minutes = (count: number) => vi.advanceTimersByTimeAsync(count * 60_000);

function signIn(expiresIn = 3600) {
  applyTokens(oauth, { access_token: 'access-0', refresh_token: 'refresh-0', id_token: idToken('user_ada', 'Ada'), expires_in: expiresIn });
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  signOutOAuth();
  dismissAllNotifications();
  renewals = [];
  asked = [];
  provider = () => renewed(renewals.length);
  website = me;
  configureWebsiteApi(`${WEBSITE}/api`);
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    if (url.endsWith('/api/desktop/token')) {
      const { refresh_token: token } = JSON.parse(String(init.body)) as { refresh_token: string };
      renewals.push(token);
      return provider(token);
    }
    if (url.startsWith(WEBSITE)) {
      const token = new Headers(init.headers).get('Authorization');
      asked.push(token && token.replace('Bearer ', ''));
      return website(asked.at(-1)!);
    }
    return unauthorized();
  }));
});
afterEach(() => {
  signOutOAuth();
  configureWebsiteApi(null);
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('a renewal the provider refuses', () => {
  it.each([['invalid_grant', 400], ['invalid_client', 401], ['unauthorized_client', 400], ['invalid_grant', 200]])(
    'signs the person out once and says so (%s, status %i)', async (error, status) => {
      signIn(65);
      provider = () => refusal(error, status);
      await minutes(5);
      expect(renewals).toEqual(['refresh-0']);
      expect([shown(), getToken(), getAuthUser(), localStorage.getItem(REFRESH)]).toEqual([null, null, null, null]);
      await vi.waitFor(() => expect(notices()).toEqual(['You were signed out of BioNodulo Cloud']));
      // The message goes with the next sign-in.
      signIn();
      expect(notices()).toEqual([]);
    },
  );

  it('offers the Account panel, in the language of the editor', async () => {
    await setLanguage('es');
    const { openPanel } = await import('../features/layout/layoutActions');
    signIn(65);
    provider = () => refusal();
    await minutes(5);
    await vi.waitFor(() => expect(getNotificationsSnapshot()).toHaveLength(1));
    const [notice] = getNotificationsSnapshot();
    expect(notice).toMatchObject({ title: 'Se cerró tu sesión de BioNodulo Cloud', tone: 'warning', duration: 0 });
    expect(notice.message).toContain('panel Cuenta');
    expect(notice.actions.map(action => action.label)).toEqual(['Abrir Cuenta']);
    notice.actions[0].onClick(notice.id);
    expect(openPanel).toHaveBeenCalledExactlyOnceWith('user');
  });

  it('says nothing when the person signs out', async () => {
    signIn();
    signOutOAuth();
    await minutes(120);
    expect([notices(), renewals]).toEqual([[], []]);
  });
});

describe('a renewal nobody answers', () => {
  it.each<[string, () => Answer]>([
    ['a network failure', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['a 500', () => Response.json({ detail: 'boom' }, { status: 500 })],
    ['a 502 page', () => new Response('<html>Bad gateway</html>', { status: 502, headers: { 'Content-Type': 'text/html' } })],
    ['a page in place of an answer', () => refusal('invalid_response', 502)],
    ['the page of a hotel network, status 200', () => refusal('invalid_response', 200)],
    ['an empty answer', () => new Response('')],
  ])('keeps the sign-in after %s and tries again', async (_case, outage) => {
    signIn(65);
    provider = outage;
    await vi.advanceTimersByTimeAsync(5_000);
    expect(renewals).toHaveLength(1);
    expect([shown()?.id, getToken()]).toEqual(['user_ada', 'access-0']);
    await vi.advanceTimersByTimeAsync(29_000);
    expect(renewals).toHaveLength(1);
    provider = () => renewed(1);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(renewals).toHaveLength(2);
    expect(getToken()).toBe('access-1');
    expect(notices()).toEqual([]);
  });

  it('shows who is signed in after a start with a run-out token and no network', async () => {
    setToken(jwt('old', -60));
    setAuthUser(ada);
    localStorage.setItem(REFRESH, 'refresh-0');
    localStorage.setItem(EXPIRY, String(Date.now() + 3_600_000));
    provider = () => Promise.reject(new TypeError('Failed to fetch'));
    await initDesktopOAuth(oauth);
    expect(shown()).toMatchObject({ id: 'user_ada', name: 'Ada' });
    // Not a refused sign-in: the request fails as without a network.
    const error = await getCurrentUser().then(() => null, reason => reason);
    expect(error).toBeInstanceOf(TypeError);
    expect(error).not.toBeInstanceOf(WebsiteApiError);
    expect(asked).toEqual([]);
  });
});

describe('a 401 of the website', () => {
  it('costs one renewal and one more try', async () => {
    signIn();
    website = token => (token === 'access-1' ? me() : unauthorized());
    await expect(getCurrentUser()).resolves.toMatchObject({ id: 'db-ada' });
    expect(renewals).toEqual(['refresh-0']);
    expect(asked).toEqual(['access-0', 'access-1']);
  });

  it('costs five requests at once one renewal, and a late one none', async () => {
    signIn();
    let answerLate!: (response: Response) => void;
    const late = new Promise<Response>(resolve => { answerLate = resolve; });
    website = token => (asked.length === 1 ? late : token === 'access-1' ? me() : unauthorized());
    const sixth = getCurrentUser();
    await Promise.all(Array.from({ length: 5 }, () => getCurrentUser()));
    expect(renewals).toHaveLength(1);
    answerLate(unauthorized());
    await expect(sixth).resolves.toMatchObject({ id: 'db-ada' });
    expect(renewals).toHaveLength(1);
    expect(asked.at(-1)).toBe('access-1');
  });

  it('goes to the caller when the new token is refused too, and then asks for none for ten minutes', async () => {
    signIn();
    website = unauthorized;
    await expect(Promise.all([getCurrentUser(), getCurrentUser()])).rejects.toMatchObject({ status: 401 });
    expect(renewals).toHaveLength(1);
    expect(shown()?.id).toBe('user_ada');
    for (let poll = 0; poll < 3; poll += 1) {
      await minutes(3);
      await expect(getCurrentUser()).rejects.toMatchObject({ status: 401 });
    }
    expect(renewals).toHaveLength(1);
    await minutes(2);
    await expect(getCurrentUser()).rejects.toMatchObject({ status: 401 });
    expect(renewals).toHaveLength(2);
    expect(notices()).toEqual([]);
  });

  it('keeps the planned renewal while it asks for none, and signing in again ends the pause', async () => {
    signIn(600);
    website = unauthorized;
    await expect(getCurrentUser()).rejects.toMatchObject({ status: 401 });
    provider = () => renewed(renewals.length, { expires_in: 120 });
    // The renewal above answered an hour; a shorter one is planned from here.
    signOutOAuth();
    signIn(120);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(renewals).toHaveLength(2);
    website = token => (token === 'access-3' ? me() : unauthorized());
    await expect(getCurrentUser()).resolves.toMatchObject({ id: 'db-ada' });
    expect(renewals).toHaveLength(3);
  });

  it('plans on during the pause', async () => {
    provider = () => renewed(renewals.length, { expires_in: 180 });
    signIn();
    website = unauthorized;
    await expect(getCurrentUser()).rejects.toMatchObject({ status: 401 });
    expect(renewals).toHaveLength(1);
    await minutes(2);
    expect(renewals).toHaveLength(2);
  });

  it('is told as an outage, not as a refused sign-in, when the renewal meets one', async () => {
    signIn();
    website = unauthorized;
    provider = () => Promise.reject(new TypeError('Failed to fetch'));
    const error = await getCurrentUser().then(() => null, reason => reason);
    expect(error).toBeInstanceOf(TypeError);
    expect(cloudTrouble(error)).toBe('noAnswer');
    // A submission that got this answer started nothing: its outcome is known.
    await expect(submitCloudRun('row')).rejects.not.toHaveProperty('outcomeUnknown');
    expect(asked).toEqual(['access-0', 'access-0']);
    expect(shown()?.id).toBe('user_ada');
  });

  it('never sends the request again for somebody who signed in meanwhile', async () => {
    signIn();
    website = token => {
      if (token !== 'access-0') return me();
      signOutOAuth();
      applyTokens(oauth, { access_token: 'EVE', refresh_token: 'refresh-eve', id_token: idToken('user_eve', 'Eve'), expires_in: 3600 });
      return unauthorized();
    };
    await expect(getCurrentUser()).rejects.toMatchObject({ status: 401 });
    expect(asked).toEqual(['access-0']);
    expect(renewals).toEqual([]);
  });

  it('is an ordinary answer of the app\'s own backend: no renewal, nobody signed out', async () => {
    signIn();
    await expect(apiGet('/collab/rooms')).rejects.toMatchObject({ status: 401 });
    expect(renewals).toEqual([]);
    expect(shown()?.id).toBe('user_ada');
  });
});

describe('a token that has run out by its own time', () => {
  it('is renewed before the request leaves, and the account stays who it is', async () => {
    signIn();
    setToken(jwt('old', -5));
    await expect(getCurrentUser()).resolves.toMatchObject({ id: 'db-ada' });
    expect(renewals).toEqual(['refresh-0']);
    expect(asked).toEqual(['access-1']);
    expect(getAuthUser()).toMatchObject({ id: 'user_ada', name: 'Ada', kind: 'account' });
    expect(shown()).toMatchObject({ id: 'user_ada', name: 'Ada' });
  });

  it('is renewed also when it runs out while the request is on its way', async () => {
    signIn();
    const old = jwt('old', 1);
    setToken(old);
    website = async token => {
      if (token !== old) return me();
      await vi.advanceTimersByTimeAsync(2_000);
      return unauthorized();
    };
    await expect(getCurrentUser()).resolves.toMatchObject({ id: 'db-ada' });
    expect(renewals).toEqual(['refresh-0']);
    expect(asked).toEqual([old, 'access-1']);
  });

  it('is renewed also while refusals ask for no renewal', async () => {
    signIn();
    website = unauthorized;
    await expect(getCurrentUser()).rejects.toMatchObject({ status: 401 });
    setToken(jwt('old', -5));
    website = me;
    await expect(getCurrentUser()).resolves.toMatchObject({ id: 'db-ada' });
    expect(renewals).toHaveLength(2);
  });

  it('still ends the stay of a guest, whose sign-in nothing renews', () => {
    localStorage.setItem(REFRESH, 'left over');
    setToken(jwt('guest', -5));
    setAuthUser({ ...ada, kind: 'guest' });
    expect([getToken(), getAuthUser()]).toEqual([null, null]);
  });
});

describe('two windows of the app', () => {
  /** A second window: modules of its own on the storage both share. */
  async function secondWindow() {
    vi.resetModules();
    const hooks = await import('../hooks/cloud/desktopOAuth');
    const { getDefaultStore: ownStore } = await import('jotai');
    const { authUserAtom: atom } = await import('../state/appAtoms');
    return { ...hooks, shown: () => ownStore().get(atom) };
  }

  it('do not sign each other out by a renewal', async () => {
    signIn(65);
    provider = token => {
      // The other window was faster: its renewal used up the token both had.
      localStorage.setItem('bionodulo_auth_token', 'access-other');
      localStorage.setItem(REFRESH, 'refresh-other');
      localStorage.setItem(EXPIRY, String(Date.now() + 3_600_000));
      return token === 'refresh-other' ? renewed(9) : refusal();
    };
    await vi.advanceTimersByTimeAsync(5_000);
    expect([shown()?.id, getToken(), localStorage.getItem(REFRESH)]).toEqual(['user_ada', 'access-other', 'refresh-other']);
    expect(notices()).toEqual([]);
    // From here on this window renews what is stored.
    await minutes(60);
    expect(renewals).toEqual(['refresh-0', 'refresh-other']);
    expect(getToken()).toBe('access-9');
  });

  it.each<[string, () => Answer]>([
    ['good', () => renewed(1)], ['a refusal', () => refusal()], ['missing', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('an answer on its way does not undo a sign-out in the other one (the answer is %s)', async (_case, answer) => {
    signIn(65);
    let release!: () => void;
    provider = () => new Promise<void>(resolve => { release = resolve; }).then(answer);
    await vi.advanceTimersByTimeAsync(5_000);
    const other = await secondWindow();
    other.signOutOAuth();
    release();
    await minutes(5);
    expect([getToken(), getAuthUser(), localStorage.getItem(REFRESH), shown()]).toEqual([null, null, null, null]);
    expect(notices()).toEqual([]);
    expect(renewals).toEqual(['refresh-0']);
  });

  it('renew one after the other where the browser has locks, and the second takes over the first one\'s answer', async () => {
    let queue: Promise<unknown> = Promise.resolve();
    const request = vi.fn((_name: string, work: () => Promise<unknown>) => {
      const turn = queue.then(work);
      queue = turn.catch(() => undefined);
      return turn;
    });
    vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { locks: { request } }));
    signIn(65);
    const other = await secondWindow();
    void other.initDesktopOAuth(oauth);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(request.mock.calls.map(([name]) => name)).toEqual(['bionodulo-oauth', 'bionodulo-oauth']);
    expect(renewals).toEqual(['refresh-0']);
    expect([shown()?.id, other.shown()?.id, getToken()]).toEqual(['user_ada', 'user_ada', 'access-1']);
    other.signOutOAuth();
  });
});

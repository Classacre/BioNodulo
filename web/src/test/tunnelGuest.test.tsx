// A guest of someone else's host: served the editor through that host's
// collaboration tunnel, which answers only the guest surface. The editor
// knows it from the host's config (also after a reload without the
// invitation) or, before that, from its address, and sends that host nothing
// it refuses: no settings read or write.

import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { isTunnelGuest } from '../auth/identity';

const invited = '/?workflow=11111111-2222-4333-8444-555555555555&invite=inv-1';

function stubAddress(address: string) {
  const url = new URL(address);
  vi.stubGlobal('location', { ...window.location, href: url.href, hostname: url.hostname, search: url.search });
}

describe('a guest of a host', () => {
  afterEach(() => vi.unstubAllGlobals());
  const at = (address: string, config: { tunnelGuest?: boolean } | null = null) => {
    stubAddress(address);
    return isTunnelGuest(config);
  };

  it('is whoever follows an invitation through a quick tunnel', () => {
    expect(at(`https://quiet-river-1234.trycloudflare.com${invited}`)).toBe(true);
  });

  it('is not the host, the hosted editor, or someone who published their own BioNodulo through a tunnel', () => {
    expect(at(`http://localhost:8188${invited}`)).toBe(false);
    expect(at(`http://127.0.0.1:8188${invited}`)).toBe(false);
    expect(at(`https://bionodulo.com/build${invited}`)).toBe(false);
    expect(at(`https://trycloudflare.com.example.org${invited}`)).toBe(false);
    expect(at('https://quiet-river-1234.trycloudflare.com/')).toBe(false);
    expect(at('https://quiet-river-1234.trycloudflare.com/?workflow=11111111-2222-4333-8444-555555555555')).toBe(false);
  });

  it('is what the host says once its config has come, also after a reload without the invitation', () => {
    expect(at('https://quiet-river-1234.trycloudflare.com/', { tunnelGuest: true })).toBe(true);
    expect(at('https://quiet-river-1234.trycloudflare.com/?workflow=11111111-2222-4333-8444-555555555555', { tunnelGuest: true })).toBe(true);
    // The host's own page on its tunnel, opened with a link to its own room.
    expect(at(`https://quiet-river-1234.trycloudflare.com${invited}`, { tunnelGuest: false })).toBe(false);
    // A host too old to say: the address decides.
    expect(at(`https://quiet-river-1234.trycloudflare.com${invited}`, {})).toBe(true);
  });
});

describe('the settings of a page on a quick tunnel', () => {
  type Store = typeof import('../settings/store');
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  async function storeAt(address: string): Promise<Store> {
    stubAddress(address);
    vi.resetModules();
    return import('../settings/store');
  }
  const requests = () => fetchSpy.mock.calls
    .filter(([url]) => String(url).endsWith('/api/settings'))
    .map(([, init]) => (init as RequestInit | undefined)?.method ?? 'GET');

  beforeEach(() => {
    localStorage.clear();
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('{}', {
      status: 200, headers: { 'Content-Type': 'application/json' },
    }));
  });
  afterEach(() => {
    window.dispatchEvent(new Event('pagehide'));
    fetchSpy.mockRestore();
    vi.unstubAllGlobals();
  });

  it('are neither read nor written for a guest, before or after the host has said so', async () => {
    const store = await storeAt('https://quiet-river-1234.trycloudflare.com/');
    store.loadServerSettings();
    store.setSetting('bionodulo.snapToGrid', true);
    await Promise.resolve();
    expect(requests()).toEqual([]);

    store.setSettingsEditorMode(true);
    store.setSetting('bionodulo.showMinimap', false);
    window.dispatchEvent(new Event('pagehide'));
    await Promise.resolve();
    expect(requests()).toEqual([]);
    // Kept in this browser all the same.
    expect(store.getSetting('bionodulo.snapToGrid')).toBe(true);
  });

  it('are read and written once the host says the page is its own', async () => {
    const store = await storeAt('https://quiet-river-1234.trycloudflare.com/');
    store.loadServerSettings();
    store.setSetting('bionodulo.snapToGrid', true);
    expect(requests()).toEqual([]);

    store.setSettingsEditorMode(false);
    expect(requests()).toEqual(['GET', 'POST']);
    const post = fetchSpy.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'POST')!;
    expect(JSON.parse(String((post[1] as RequestInit).body)).settings).toEqual({ 'bionodulo.snapToGrid': true });
  });

  it('are read at once on any other address, as before', async () => {
    const store = await storeAt('http://127.0.0.1:8188/');
    store.loadServerSettings();
    expect(requests()).toEqual(['GET']);
  });
});

describe('the settings of a page whose config does not come', () => {
  type Store = typeof import('../settings/store');
  type Config = typeof import('../hooks/cloud/useCloudConfig');
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let config: 'fails' | 'empty';

  /** The page at this address: its settings store and the hook that reads /api/config, loaded fresh. */
  async function pageAt(address: string): Promise<Store> {
    stubAddress(address);
    vi.resetModules();
    const store = await import('../settings/store');
    const { useCloudConfig } = await import('../hooks/cloud/useCloudConfig') as Config;
    store.loadServerSettings();
    renderHook(() => useCloudConfig());
    await waitFor(() => expect(fetchSpy.mock.calls.some(([url]) => String(url).endsWith('/config'))).toBe(true));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    return store;
  }
  // Any request for settings, to the app's backend or to the hosted editor's.
  const settingsRequests = () => fetchSpy.mock.calls
    .filter(([url]) => /\/settings$/.test(String(url)))
    .map(([url, init]) => `${(init as RequestInit | undefined)?.method ?? 'GET'} ${new URL(String(url), 'http://page').pathname}`);

  beforeEach(() => {
    localStorage.clear();
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: RequestInfo | URL) => {
      if (String(url).endsWith('/config')) {
        if (config === 'fails') throw new TypeError('Failed to fetch');
        return new Response('null', { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
  });
  afterEach(() => {
    window.dispatchEvent(new Event('pagehide'));
    fetchSpy.mockRestore();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it.each(['fails', 'empty'] as const)('keeps them in this browser in the hosted editor when the config %s, and sends none', async outcome => {
    config = outcome;
    vi.stubEnv('VITE_EDITOR_API_BASE', '/api/editor');
    const store = await pageAt('https://bionodulo.com/build');
    store.setSetting('bionodulo.snapToGrid', true);
    window.dispatchEvent(new Event('pagehide'));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(settingsRequests()).toEqual([]);
    expect(store.getSetting('bionodulo.snapToGrid')).toBe(true);
  });

  it('keeps them in this browser for a guest who followed an invitation, and sends none', async () => {
    config = 'fails';
    const store = await pageAt(`https://quiet-river-1234.trycloudflare.com${invited}`);
    store.setSetting('bionodulo.snapToGrid', true);
    window.dispatchEvent(new Event('pagehide'));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(settingsRequests()).toEqual([]);
  });

  it('reads and writes them on the host\'s own quick tunnel page once the config failed, as on any other address', async () => {
    config = 'fails';
    const store = await pageAt('https://quiet-river-1234.trycloudflare.com/');
    store.setSetting('bionodulo.snapToGrid', true);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(settingsRequests()).toEqual(['GET /api/settings', 'POST /api/settings']);
  });
});

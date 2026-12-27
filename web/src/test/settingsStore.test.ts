import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

type Store = typeof import('../settings/store');

let fetchSpy: ReturnType<typeof vi.spyOn>;
let serverSettings: Record<string, unknown>;

/** A fresh copy of the store, reading whatever localStorage holds now. */
async function loadStore(): Promise<Store> {
  vi.resetModules();
  return import('../settings/store');
}

function settingsPosts(): Array<{ body: Record<string, unknown>; keepalive: boolean }> {
  return fetchSpy.mock.calls
    .filter(([url, init]) => String(url).endsWith('/api/settings') && (init as RequestInit | undefined)?.method === 'POST')
    .map(([, init]) => {
      const request = init as RequestInit;
      return { body: JSON.parse(String(request.body)).settings, keepalive: Boolean(request.keepalive) };
    });
}

function storedBlob(): Record<string, unknown> {
  return JSON.parse(localStorage.getItem('bionodulo.settings') || '{}');
}

beforeEach(() => {
  localStorage.clear();
  serverSettings = {};
  fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (_url, init) => new Response(
    JSON.stringify((init as RequestInit | undefined)?.method === 'POST' ? { status: 'saved' } : serverSettings),
    { status: 200, headers: { 'Content-Type': 'application/json' } },
  ));
});

afterEach(() => {
  // Each test loads its own copy of the store; send what a copy still holds
  // now, so a later test does not see it.
  window.dispatchEvent(new Event('pagehide'));
  vi.useRealTimers();
  fetchSpy.mockRestore();
});

describe('settings store', () => {
  it('notifies only the subscribers of the key that changed', async () => {
    const store = await loadStore();
    const onGrid = vi.fn();
    const onMinimap = vi.fn();
    store.subscribeSetting('bionodulo.snapToGrid', onGrid);
    store.subscribeSetting('bionodulo.showMinimap', onMinimap);

    store.setSetting('bionodulo.snapToGrid', true);
    expect(onGrid).toHaveBeenCalledTimes(1);
    expect(onMinimap).not.toHaveBeenCalled();

    // Writing the value it already has is not a change.
    store.setSetting('bionodulo.snapToGrid', true);
    expect(onGrid).toHaveBeenCalledTimes(1);
  });

  it('re-renders a component only for the setting it reads', async () => {
    const store = await loadStore();
    let renders = 0;
    const { result } = renderHook(() => {
      renders += 1;
      return store.useSetting('bionodulo.canvas.showGrid');
    });
    expect(result.current[0]).toBe(true);
    const before = renders;

    act(() => store.setSetting('bionodulo.canvas.edgeArrows', true));
    expect(renders).toBe(before);

    act(() => result.current[1](false));
    expect(result.current[0]).toBe(false);
    expect(renders).toBe(before + 1);
  });

  it('sends a change at once, and the quick changes after it in one request', async () => {
    vi.useFakeTimers();
    const store = await loadStore();

    store.setSetting('bionodulo.llm.model', 'g');
    expect(settingsPosts()).toEqual([{ body: { 'bionodulo.llm.model': 'g' }, keepalive: false }]);

    store.setSetting('bionodulo.llm.model', 'gp');
    store.setSetting('bionodulo.llm.model', 'gpt-5');
    store.setSetting('bionodulo.canvas.gridSize', 24);
    expect(settingsPosts()).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);
    expect(settingsPosts()).toEqual([
      { body: { 'bionodulo.llm.model': 'g' }, keepalive: false },
      { body: { 'bionodulo.llm.model': 'gpt-5', 'bionodulo.canvas.gridSize': 24 }, keepalive: false },
    ]);

    // A window with nothing in it ends the batching: the next change goes at once again.
    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS * 2);
    expect(settingsPosts()).toHaveLength(2);
    store.setSetting('bionodulo.canvas.gridSize', 32);
    expect(settingsPosts()).toHaveLength(3);
    expect(settingsPosts()[2]).toEqual({ body: { 'bionodulo.canvas.gridSize': 32 }, keepalive: false });
  });

  it('sends one request per window while a value keeps changing', async () => {
    vi.useFakeTimers();
    const store = await loadStore();

    for (let step = 0; step < 20; step += 1) {
      store.setSetting('bionodulo.canvas.gridSize', 10 + step);
      await vi.advanceTimersByTimeAsync(100);
    }
    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);

    const posts = settingsPosts();
    expect(posts.length).toBeLessThanOrEqual(7);
    expect(posts.at(-1)!.body).toEqual({ 'bionodulo.canvas.gridSize': 29 });
  });

  it('still sends a value the browser already had, without notifying anyone', async () => {
    vi.useFakeTimers();
    const store = await loadStore();
    const listener = vi.fn();
    store.subscribeSetting('bionodulo.collab.enabled', listener);

    store.setSetting('bionodulo.collab.enabled', false);
    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);

    expect(listener).not.toHaveBeenCalled();
    expect(settingsPosts()).toEqual([{ body: { 'bionodulo.collab.enabled': false }, keepalive: false }]);
  });

  it('sends a change made just before the page goes away again with keepalive', async () => {
    vi.useFakeTimers();
    const store = await loadStore();

    store.setSetting('bionodulo.execution.maxWorkers', 8);
    // The window closes while the first request may still be on its way.
    window.dispatchEvent(new Event('pagehide'));

    expect(settingsPosts()).toEqual([
      { body: { 'bionodulo.execution.maxWorkers': 8 }, keepalive: false },
      { body: { 'bionodulo.execution.maxWorkers': 8 }, keepalive: true },
    ]);
    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);
    expect(settingsPosts()).toHaveLength(2);
  });

  it('flushes collected changes with keepalive when the page becomes hidden', async () => {
    vi.useFakeTimers();
    const store = await loadStore();
    let visibility: DocumentVisibilityState = 'visible';
    const visibilitySpy = vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
    try {
      store.setSetting('bionodulo.cacheEnabled', false);
      await vi.advanceTimersByTimeAsync(0);
      store.setSetting('bionodulo.execution.maxWorkers', 6);

      // Coming back into view sends nothing early.
      document.dispatchEvent(new Event('visibilitychange'));
      expect(settingsPosts()).toHaveLength(1);

      visibility = 'hidden';
      document.dispatchEvent(new Event('visibilitychange'));
      expect(settingsPosts()).toEqual([
        { body: { 'bionodulo.cacheEnabled': false }, keepalive: false },
        { body: { 'bionodulo.execution.maxWorkers': 6 }, keepalive: true },
      ]);
      await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);
      expect(settingsPosts()).toHaveLength(2);
    } finally {
      visibilitySpy.mockRestore();
    }
  });

  it('never keeps the API key in localStorage', async () => {
    vi.useFakeTimers();
    const store = await loadStore();

    store.setSetting('bionodulo.llm.apiKey', 'sk-test-only');
    store.setSetting('bionodulo.llm.provider', 'anthropic');

    expect(storedBlob()).not.toHaveProperty('bionodulo.llm.apiKey');
    expect(JSON.stringify(storedBlob())).not.toContain('sk-test-only');
    expect(storedBlob()['bionodulo.llm.provider']).toBe('anthropic');
    // Reads only say whether a key is stored.
    expect(store.getSetting('bionodulo.llm.apiKey')).toBe(store.SECRET_IS_SET);

    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);
    expect(settingsPosts().map(post => post.body)).toEqual([
      { 'bionodulo.llm.apiKey': 'sk-test-only' },
      { 'bionodulo.llm.provider': 'anthropic' },
    ]);

    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);
    store.setSetting('bionodulo.llm.apiKey', '');
    expect(store.getSetting('bionodulo.llm.apiKey')).toBe('');
    expect(settingsPosts()[2].body).toEqual({ 'bionodulo.llm.apiKey': '' });
  });

  it('never sends the masked placeholder back as the key', async () => {
    vi.useFakeTimers();
    const store = await loadStore();

    store.setSetting('bionodulo.llm.apiKey', '***');
    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);
    expect(settingsPosts()).toHaveLength(0);
  });

  it('removes a key an earlier version left in localStorage', async () => {
    localStorage.setItem('bionodulo.settings', JSON.stringify({
      'bionodulo.llm.apiKey': 'sk-left-behind',
      'bionodulo.snapToGrid': true,
    }));
    const store = await loadStore();

    expect(storedBlob()).toEqual({ 'bionodulo.snapToGrid': true });
    expect(store.getSetting('bionodulo.snapToGrid')).toBe(true);
    expect(store.getSetting('bionodulo.llm.apiKey')).toBe('');
  });

  it('takes the key status from the backend and keeps masked values out of other settings', async () => {
    serverSettings = {
      'bionodulo.llm.apiKey': '***',
      'bionodulo.llm.model': 'claude-sonnet',
      'bionodulo.llm.baseUrl': '***',
    };
    const store = await loadStore();
    const { result } = renderHook(() => store.useSettingsReady());

    await vi.waitFor(() => expect(result.current).toBe(true));
    expect(store.getSetting('bionodulo.llm.apiKey')).toBe(store.SECRET_IS_SET);
    expect(store.getSetting('bionodulo.llm.model')).toBe('claude-sonnet');
    expect(store.getSetting('bionodulo.llm.baseUrl')).toBe('');
    expect(storedBlob()).not.toHaveProperty('bionodulo.llm.apiKey');
  });

  it('keeps a change made while the backend copy was loading', async () => {
    vi.useFakeTimers();
    serverSettings = { 'bionodulo.canvas.edgeType': 'step' };
    const store = await loadStore();

    store.loadServerSettings();
    store.setSetting('bionodulo.canvas.edgeType', 'straight');
    await vi.advanceTimersByTimeAsync(0);

    expect(store.getSetting('bionodulo.canvas.edgeType')).toBe('straight');
  });

  it('rejects a number setting that is not a finite number', async () => {
    const store = await loadStore();

    store.setSetting('bionodulo.llm.temperature', Number.NaN);
    store.setSettings({ 'bionodulo.llm.maxTokens': Number.POSITIVE_INFINITY });

    expect(store.getSetting('bionodulo.llm.temperature')).toBe(0.2);
    expect(store.getSetting('bionodulo.llm.maxTokens')).toBe(4096);
    expect(storedBlob()['bionodulo.llm.temperature']).toBeUndefined();
  });

  it('reads stored values as the type the schema declares', async () => {
    localStorage.setItem('bionodulo.settings', JSON.stringify({
      'bionodulo.snapToGrid': 'true',
      'bionodulo.canvas.gridSize': '32',
      'bionodulo.canvas.edgeType': 'zigzag',
      'bionodulo.queueHistorySize': 'lots',
    }));
    const store = await loadStore();

    expect(store.getSetting('bionodulo.snapToGrid')).toBe(true);
    expect(store.getSetting('bionodulo.canvas.gridSize')).toBe(32);
    expect(store.getSetting('bionodulo.canvas.edgeType')).toBe('bezier');
    expect(store.getSetting('bionodulo.queueHistorySize')).toBe(100);
  });

  it('stays local in the cloud editor', async () => {
    vi.useFakeTimers();
    const store = await loadStore();
    store.setSettingsEditorMode(true);

    store.setSetting('bionodulo.cacheEnabled', false);
    store.loadServerSettings();
    await vi.advanceTimersByTimeAsync(store.REMOTE_WRITE_DELAY_MS);

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(storedBlob()['bionodulo.cacheEnabled']).toBe(false);
  });

  it('counts as the backend\'s own once its copy was read, until a write is lost', async () => {
    const store = await loadStore();
    const { result } = renderHook(() => store.useSettingsAsBackend());
    expect(result.current).toBe(false);

    act(() => store.loadServerSettings());
    await vi.waitFor(() => expect(result.current).toBe(true));

    fetchSpy.mockRejectedValue(new TypeError('Failed to fetch'));
    await act(async () => { store.setSetting('bionodulo.llm.baseUrl', 'http://localhost:11434/v1'); });
    await vi.waitFor(() => expect(result.current).toBe(false));
  });

  it('never counts as the backend\'s own when its copy cannot be read or there is none', async () => {
    fetchSpy.mockRejectedValue(new TypeError('Failed to fetch'));
    const offline = await loadStore();
    const reading = renderHook(() => ({ ready: offline.useSettingsReady(), known: offline.useSettingsAsBackend() }));
    await vi.waitFor(() => expect(reading.result.current.ready).toBe(true));
    expect(reading.result.current.known).toBe(false);

    const hosted = await loadStore();
    hosted.setSettingsEditorMode(true);
    const cloud = renderHook(() => ({ ready: hosted.useSettingsReady(), known: hosted.useSettingsAsBackend() }));
    await vi.waitFor(() => expect(cloud.result.current.ready).toBe(true));
    expect(cloud.result.current.known).toBe(false);
  });
});

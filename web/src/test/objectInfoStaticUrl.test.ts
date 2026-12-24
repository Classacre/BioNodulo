// A hosted build reads the node catalogue from the file it staged beside its
// assets; the editing API is only the fallback. Builds without that file ask
// the API exactly as before.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiGet } from '../api/client';
import type { McpCloudRuntime } from '../mcp/runtime';
import { logError } from '../state/logging';

vi.mock('../api/client', () => ({ apiGet: vi.fn(), ApiError: class ApiError extends Error {} }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const STATIC_URL = '/build/assets/object_info.0123abcd.json';
const catalogue = { input_fastq: { name: 'input_fastq', category: 'Input', output: ['FASTQ_LIST'] } };
const fromApi = { from_api: { name: 'from_api', category: 'Input' } };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

async function loadModule() {
  return import('../api/objectInfoPrefetch');
}

describe('the static node catalogue', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.resetModules();
    vi.mocked(apiGet).mockReset();
    vi.mocked(logError).mockReset();
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it('is read from the staged file without credentials, and the API is not asked', async () => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    fetchMock.mockResolvedValue(jsonResponse(catalogue));
    const { takeObjectInfoRequest } = await loadModule();

    await expect(takeObjectInfoRequest().response).resolves.toEqual(catalogue);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(STATIC_URL);
    expect(init?.credentials).toBe('omit');
    expect(init?.headers).toBeUndefined();
    expect(apiGet).not.toHaveBeenCalled();
    expect(logError).not.toHaveBeenCalled();
  });

  it('is what the start-up prefetches, so the hook takes it over without asking the API', async () => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    fetchMock.mockResolvedValue(jsonResponse(catalogue));
    const { prefetchObjectInfo, takeObjectInfoRequest } = await loadModule();

    prefetchObjectInfo();
    prefetchObjectInfo();
    await expect(takeObjectInfoRequest().response).resolves.toEqual(catalogue);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(apiGet).not.toHaveBeenCalled();
  });

  it.each([
    ['a 404', () => Promise.resolve(new Response('Not found', { status: 404, statusText: 'Not Found' }))],
    ['a network error', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['a body that is not JSON', () => Promise.resolve(new Response('<!doctype html><title>x</title>', { status: 200 }))],
  ])('falls back to the API once after %s and logs it', async (_case, answer) => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    fetchMock.mockImplementation(answer);
    vi.mocked(apiGet).mockResolvedValue(fromApi);
    const { takeObjectInfoRequest } = await loadModule();

    await expect(takeObjectInfoRequest().response).resolves.toEqual(fromApi);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(apiGet).toHaveBeenCalledTimes(1);
    expect(vi.mocked(apiGet).mock.calls[0][0]).toBe('/object_info');
    expect(logError).toHaveBeenCalledTimes(1);
    expect(vi.mocked(logError).mock.calls[0][0]).toBe('objectInfo.static');
  });

  it.each([
    ['a list', []], ['no nodes', {}], ['a text', 'text'], ['null', null], ['entries that are no nodes', { a: 1 }],
  ])('falls back to the API once when the file holds %s', async (_case, body) => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    fetchMock.mockImplementation(async () => jsonResponse(body));
    vi.mocked(apiGet).mockResolvedValue(fromApi);
    const { takeObjectInfoRequest } = await loadModule();

    await expect(takeObjectInfoRequest().response).resolves.toEqual(fromApi);
    expect(apiGet).toHaveBeenCalledTimes(1);
    expect(vi.mocked(logError).mock.calls.map(([scope]) => scope)).toEqual(['objectInfo.static']);

    // Retry reads the same broken file, and gets the nodes from the API again.
    await expect(takeObjectInfoRequest().response).resolves.toEqual(fromApi);
    expect(apiGet).toHaveBeenCalledTimes(2);
  });

  describe('on a line that goes silent', () => {
    beforeEach(() => { vi.useFakeTimers(); });
    afterEach(() => { vi.useRealTimers(); });

    /** A file whose pieces arrive at the given seconds; it ends with the last one when `ends`, else stays open. */
    function slowFile(pieces: Array<[second: number, text: string]>, ends: boolean) {
      fetchMock.mockImplementation(async (_url, init) => new Response(new ReadableStream<Uint8Array>({
        start(controller) {
          init?.signal?.addEventListener('abort', () => controller.error(init.signal?.reason));
          pieces.forEach(([second, text], index) => setTimeout(() => {
            if (init?.signal?.aborted) return;
            controller.enqueue(new TextEncoder().encode(text));
            if (ends && index === pieces.length - 1) controller.close();
          }, second * 1000));
        },
      }), { status: 200 }));
    }
    const text = JSON.stringify(catalogue);

    it.each([
      ['that never answers', () => fetchMock.mockImplementation((_url, init) => new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(init.signal?.reason));
      })), 0],
      ['that stops half way', () => slowFile([[3, text.slice(0, 20)]], false), 3],
    ])('gives up a file %s after 10 s of silence, ends its request and asks the API once', async (_case, answer, lastByteAt) => {
      vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
      answer();
      vi.mocked(apiGet).mockResolvedValue(fromApi);
      const { takeObjectInfoRequest } = await loadModule();
      const { response } = takeObjectInfoRequest();

      await vi.advanceTimersByTimeAsync((lastByteAt as number) * 1000 + 9_900);
      expect(apiGet).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(200);

      await expect(response).resolves.toEqual(fromApi);
      expect(fetchMock.mock.calls[0][1]?.signal?.aborted).toBe(true);
      expect(apiGet).toHaveBeenCalledTimes(1);
      expect(logError).toHaveBeenCalledTimes(1);
      expect(vi.getTimerCount()).toBe(0);
    });

    it('waits for a slow file that keeps arriving', async () => {
      vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
      const third = Math.ceil(text.length / 3);
      slowFile([[8, text.slice(0, third)], [16, text.slice(third, 2 * third)], [24, text.slice(2 * third)]], true);
      const { takeObjectInfoRequest } = await loadModule();
      const { response } = takeObjectInfoRequest();
      await vi.advanceTimersByTimeAsync(24_000);

      await expect(response).resolves.toEqual(catalogue);
      expect(apiGet).not.toHaveBeenCalled();
      expect(logError).not.toHaveBeenCalled();
      expect(vi.getTimerCount()).toBe(0);
    });

    it('asks nobody when the request is ended from outside half way', async () => {
      vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
      slowFile([[3, text.slice(0, 20)]], false);
      const { takeObjectInfoRequest } = await loadModule();
      const request = takeObjectInfoRequest();
      const ended = expect(request.response).rejects.toMatchObject({ name: 'AbortError' });
      await vi.advanceTimersByTimeAsync(5_000);
      request.abort();
      await ended;
      await vi.advanceTimersByTimeAsync(20_000);
      expect(apiGet).not.toHaveBeenCalled();
      expect(logError).not.toHaveBeenCalled();
    });
  });

  it('reports a failing fallback to whoever takes the request', async () => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    fetchMock.mockResolvedValue(new Response('', { status: 404 }));
    const offline = new Error('offline');
    vi.mocked(apiGet).mockRejectedValue(offline);
    const { takeObjectInfoRequest } = await loadModule();

    await expect(takeObjectInfoRequest().response).rejects.toBe(offline);
    expect(apiGet).toHaveBeenCalledTimes(1);
  });

  it('does not fall back to the API when the request is aborted', async () => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    fetchMock.mockImplementation((_url, init) => new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    }));
    const { takeObjectInfoRequest } = await loadModule();

    const request = takeObjectInfoRequest();
    request.abort();

    await expect(request.response).rejects.toMatchObject({ name: 'AbortError' });
    expect(apiGet).not.toHaveBeenCalled();
    expect(logError).not.toHaveBeenCalled();
  });

  it('is not used by a build without the file: only the API is asked', async () => {
    vi.mocked(apiGet).mockResolvedValue(fromApi);
    const { takeObjectInfoRequest, staticObjectInfoUrl } = await loadModule();

    expect(staticObjectInfoUrl()).toBeUndefined();
    await expect(takeObjectInfoRequest().response).resolves.toEqual(fromApi);

    expect(fetchMock).not.toHaveBeenCalled();
    expect(apiGet).toHaveBeenCalledTimes(1);
    expect(vi.mocked(apiGet).mock.calls[0][0]).toBe('/object_info');
  });

  it('is not used inside an MCP app, whose page cannot reach the site path', async () => {
    vi.stubEnv('VITE_OBJECT_INFO_URL', STATIC_URL);
    // The module registry was reset: install into the instance the catalogue module sees.
    const { installMcpRuntime } = await import('../mcp/runtime');
    installMcpRuntime({} as McpCloudRuntime);
    vi.mocked(apiGet).mockResolvedValue(fromApi);
    const { takeObjectInfoRequest, staticObjectInfoUrl } = await loadModule();

    expect(staticObjectInfoUrl()).toBeUndefined();

    await expect(takeObjectInfoRequest().response).resolves.toEqual(fromApi);

    expect(fetchMock).not.toHaveBeenCalled();
    expect(apiGet).toHaveBeenCalledTimes(1);
    installMcpRuntime(undefined);
  });
});

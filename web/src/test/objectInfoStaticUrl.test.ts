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

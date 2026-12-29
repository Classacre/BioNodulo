import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CLOUD_RUN_SNAPSHOT_TIMEOUT_MS, CloudRunPollingError, getCloudRunForPolling } from '../api/website';
import { configureWebsiteApi } from '../api/session';

vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));

const snapshot = { id: 'run-a', status: 'queued', logs: '', createdAt: '2026-10-23T04:49:35Z',
  errorMessage: null, completedAt: null, creditsUsed: null, durationMs: null, outputLocation: null };

beforeEach(() => { vi.useFakeTimers(); configureWebsiteApi(null); });
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('polling-only cloud snapshot deadline', () => {
  it.each(['headers', 'body'] as const)('bounds pending %s and ignores its late response without retrying', async phase => {
    let finish!: (value: unknown) => void;
    const pending = new Promise(resolve => { finish = resolve; });
    const fetchMock = vi.fn().mockImplementation(() => phase === 'headers' ? pending : Promise.resolve({
      ok: true, json: () => pending,
    }));
    vi.stubGlobal('fetch', fetchMock);
    const outcome = getCloudRunForPolling('run-a', new AbortController().signal).catch(error => error);
    await vi.advanceTimersByTimeAsync(CLOUD_RUN_SNAPSHOT_TIMEOUT_MS);
    expect(await outcome).toMatchObject({ name: 'CloudRunPollingError', kind: 'timeout' });
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    finish(phase === 'headers' ? new Response(JSON.stringify(snapshot)) : snapshot);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('observes a late rejected non-abortable request and releases an owner abort immediately', async () => {
    let reject!: (error: Error) => void;
    const fetchMock = vi.fn().mockImplementation(() => new Promise((_, fail) => { reject = fail; }));
    vi.stubGlobal('fetch', fetchMock);
    const owner = new AbortController();
    const outcome = getCloudRunForPolling('run-a', owner.signal).catch(error => error);
    owner.abort();
    expect(await outcome).toMatchObject({ kind: 'aborted' });
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    reject(new Error('late transport rejection'));
    await vi.advanceTimersByTimeAsync(CLOUD_RUN_SNAPSHOT_TIMEOUT_MS);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('does not start a request for an already-retired owner', async () => {
    const fetchMock = vi.fn(); vi.stubGlobal('fetch', fetchMock);
    const owner = new AbortController(); owner.abort();
    await expect(getCloudRunForPolling('run-a', owner.signal)).rejects.toMatchObject({ kind: 'aborted' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([401, 403, 503])('reports HTTP%s without leaking response content or changing run state', async status => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('private upstream body', { status })));
    const error = await getCloudRunForPolling('run-a', new AbortController().signal).catch(error => error);
    expect(error).toBeInstanceOf(CloudRunPollingError);
    expect(error).toMatchObject({ kind: 'http', status });
    expect(error.message).not.toContain('private');
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(['invalid-json', 'wrong-run', 'unknown-status'] as const)('rejects %s as unavailable monitoring', async kind => {
    const value = kind === 'wrong-run' ? { ...snapshot, id: 'other-run' } : { ...snapshot, status: 'maybe' };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(kind === 'invalid-json' ? '<html>' : JSON.stringify(value))));
    await expect(getCloudRunForPolling('run-a', new AbortController().signal)).rejects.toMatchObject({ kind: 'invalid-response' });
  });

  it('returns the actual snapshot with cookie authority and no leftover deadline', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...snapshot, workflowContext: {
      schemaVersion: 1, workflowName: 'Submitted example', executionNodeIds: ['a', 'b'],
    } })));
    vi.stubGlobal('fetch', fetchMock);
    expect(await getCloudRunForPolling('run-a', new AbortController().signal)).toMatchObject(snapshot);
    expect(fetchMock).toHaveBeenCalledWith('/api/runs/run-a', expect.objectContaining({ credentials: 'include' }));
    expect(new Headers(fetchMock.mock.calls[0][1].headers).has('Authorization')).toBe(false);
    expect(vi.getTimerCount()).toBe(0);
  });
});

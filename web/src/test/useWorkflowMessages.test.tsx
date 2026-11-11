import { act, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { closeEvents, connectEvents } from '../api/events';
import { useWorkflowMessages } from '../hooks/workflow/useWorkflowMessages';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { nodeDownloadProgressAtom } from '../state/runAtoms';
import { getRuns, setRuns } from '../state/runs';
import type { NodeStatus, RunRecord } from '../types';
import { FakeWebSocket, installFakeWebSocket } from './helpers/fakeWebSocket';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn(), toastError: vi.fn() }));
vi.mock('../api/client', () => ({ apiGet: mocks.apiGet }));
vi.mock('../state/notifications', () => ({ toast: { error: mocks.toastError } }));

function record(patch: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return { workflow_name: 'Workflow', status: 'running', node_statuses: [], node_outputs: {},
    execution_plan: [], previews: {}, artifacts: {}, ...patch };
}

/** Mount the hook on an injected subscription and return a sender. */
function mountMessages() {
  let handler: ((data: unknown) => void) | undefined;
  const subscribe = (next: (data: unknown) => void) => {
    handler = next;
    return () => { if (handler === next) handler = undefined; };
  };
  renderHook(() => useWorkflowMessages(subscribe));
  return (message: unknown) => act(() => handler?.(message));
}

function logMessages(): string[] {
  flushLogs();
  return getDefaultStore().get(logsAtom).map(entry => entry.message);
}

beforeEach(() => {
  vi.clearAllMocks();
  setRuns([]);
  setLogs([]);
});

describe('workflow completion progress', () => {
  it.each([
    { status: 'completed', secondStatus: 'completed', includeResult: true },
    { status: 'completed', secondStatus: 'cached', includeResult: false },
    { status: 'failed', secondStatus: 'error', includeResult: true },
  ] as const)('recovers missed node events from a $status snapshot (result=$includeResult)', async ({ status, secondStatus, includeResult }) => {
    const nodeStatuses: NodeStatus[] = [
      { node_id: 'input', status: 'completed' },
      { node_id: 'normalize', status: secondStatus, ...(secondStatus === 'error' ? { error: 'Invalid counts' } : {}) },
    ];
    mocks.apiGet.mockResolvedValue({
      run_id: 'fast-run', status, node_statuses: nodeStatuses,
      execution_plan: ['input', 'normalize'],
      ...(includeResult ? { result: { previews: [{ node_id: 'input', path: 'counts.tsv' }] } } : {}),
    });
    setRuns([record({ run_id: 'fast-run', workflow_name: 'Tiny workflow', status: 'pending', execution_plan: ['input'] })]);
    const send = mountMessages();

    // Deliberately omit node_start/node_complete: the server snapshot is the
    // only available source of node progress, as in a fast browser run.
    send({ type: 'queue_finish', data: { run_id: 'fast-run', status } });
    await waitFor(() => expect(getRuns()[0].node_statuses).toEqual(nodeStatuses));
    expect(getRuns()[0].execution_plan).toEqual(['input', 'normalize']);
    expect(getRuns()[0].status).toBe(status === 'failed' ? 'error' : 'completed');
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/fast-run');
    if (includeResult) await waitFor(() => expect(getRuns()[0].previews).toEqual({ input: 'counts.tsv' }));
    expect(mocks.toastError).toHaveBeenCalledTimes(status === 'failed' ? 1 : 0);
  });

  it('recovers a cache hit omitted by the older top-level run summary', async () => {
    mocks.apiGet.mockResolvedValue({
      run_id: 'cached-run', status: 'completed',
      execution_plan: ['input'], node_statuses: [{ node_id: 'input', status: 'completed' }],
      result: {
        node_results: {
          input: { status: 'completed' },
          normalize: { status: 'cached' },
          unreported: { outputs: {} },
        },
      },
    });
    const send = mountMessages();
    send({ type: 'queue_finish', data: { run_id: 'cached-run', status: 'completed' } });
    await waitFor(() => expect(getRuns()[0]).toMatchObject({
      status: 'completed', execution_plan: ['input', 'normalize'],
      node_statuses: [{ node_id: 'input', status: 'completed' }, { node_id: 'normalize', status: 'cached' }],
    }));
    expect(JSON.stringify(getRuns())).not.toContain('unreported');
  });

  it('reconciles queue_error so completed upstream nodes stay completed', async () => {
    mocks.apiGet.mockResolvedValue({
      run_id: 'failed-run', status: 'failed',
      // Reproduce the older/in-flight top-level snapshot seen by the browser.
      node_statuses: [{ node_id: 'input', status: 'completed' }],
      execution_plan: ['input', 'validate'],
      result: {
        node_results: {
          input: { status: 'completed' },
          validate: { status: 'failed', error: 'BED coordinates contradict declaration' },
        },
      },
    });
    setRuns([record({
      run_id: 'failed-run', workflow_name: 'Coordinate validation',
      node_statuses: [{ node_id: 'input', status: 'running' }, { node_id: 'validate', status: 'running' }],
      execution_plan: ['input', 'validate'],
    })]);
    const send = mountMessages();

    send({ type: 'queue_error', data: { run_id: 'failed-run', error: 'Workflow failed' } });
    // The sweep marks the stragglers failed at once; the snapshot then restores the truth.
    await waitFor(() => expect(getRuns()[0].node_statuses).toEqual([
      { node_id: 'input', status: 'completed' },
      { node_id: 'validate', status: 'error', error: 'BED coordinates contradict declaration' },
    ]));
    expect(getRuns()[0].status).toBe('error');
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/failed-run');
    expect(mocks.toastError).toHaveBeenCalledWith('Run failed', expect.objectContaining({
      message: expect.stringContaining('Coordinate validation'),
    }));
  });
});

describe('event handling', () => {
  it('records node lifecycle statuses on the run', () => {
    setRuns([record({ run_id: 'r1' })]);
    const send = mountMessages();
    send({ type: 'node_start', data: { run_id: 'r1', node_id: 'a', progress: '1/4', node_type: 'Reader' } });
    send({ type: 'node_complete', data: { run_id: 'r1', node_id: 'a' } });
    send({ type: 'node_cache_hit', data: { run_id: 'r1', node_id: 'b' } });
    send({ type: 'node_skip', data: { run_id: 'r1', node_id: 'c', reason: 'off' } });
    send({ type: 'node_bypass', data: { run_id: 'r1', node_id: 'd' } });
    send({ type: 'node_error', data: { run_id: 'r1', node_id: 'e', error: 'boom' } });
    expect(getRuns()[0].node_statuses).toEqual([
      { node_id: 'a', status: 'completed' },
      { node_id: 'b', status: 'cached' },
      { node_id: 'c', status: 'skipped' },
      { node_id: 'd', status: 'skipped' },
      { node_id: 'e', status: 'error', error: 'boom' },
    ]);
    flushLogs();
    expect(getDefaultStore().get(logsAtom).map(entry => [entry.node_id, entry.level])).toEqual([
      ['a', 'info'], ['a', 'success'], ['b', 'info'], ['c', 'warn'], ['d', 'warn'], ['e', 'error'],
    ]);
  });

  it('merges a preview into the run and keeps earlier previews', () => {
    setRuns([record({ run_id: 'r1', previews: { a: 'a.png' } })]);
    const send = mountMessages();
    send({ type: 'preview', data: { run_id: 'r1', node_id: 'b', path: 'b.png' } });
    expect(getRuns()[0].previews).toEqual({ a: 'a.png', b: 'b.png' });
  });

  it('files install logs under their job, and pixi installer logs under install-pixi', () => {
    const send = mountMessages();
    send({ type: 'install.log', data: { job_id: 'env-job', message: 'resolving' } });
    send({ type: 'install.log', data: { message: 'downloading pixi', level: 'warn' } });
    flushLogs();
    expect(getDefaultStore().get(logsAtom).map(entry => [entry.run_id, entry.node_id, entry.level, entry.message])).toEqual([
      ['env-job', 'host', 'info', 'resolving'],
      ['install-pixi', 'host', 'warn', 'downloading pixi'],
    ]);
  });

  it('tracks node download progress and clears it when done', () => {
    const send = mountMessages();
    send({ type: 'node_download_progress', data: { node_id: 'n', downloaded_bytes: 5, total_bytes: 10 } });
    expect(getDefaultStore().get(nodeDownloadProgressAtom).n).toEqual({ downloaded: 5, total: 10, url: undefined });
    send({ type: 'node_download_progress', data: { node_id: 'n', done: true } });
    expect(getDefaultStore().get(nodeDownloadProgressAtom)).not.toHaveProperty('n');
  });

  it('ignores frames it does not handle', () => {
    const send = mountMessages();
    send({ type: 'connected', data: {} });
    send({ type: 'ping' });
    send({ type: 'constructor', data: { run_id: 'r1', node_id: 'a' } });
    send({ type: 'toString', data: { run_id: 'r1', node_id: 'a' } });
    send('not an object');
    expect(logMessages()).toEqual([]);
    expect(getRuns()).toEqual([]);
  });
});

describe('reconnect', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    installFakeWebSocket();
  });

  afterEach(() => {
    closeEvents();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('reconciles runs that finished while the socket was down', async () => {
    setRuns([
      record({ run_id: 'finished', status: 'running', node_statuses: [{ node_id: 'a', status: 'running' }], execution_plan: ['a'] }),
      record({ run_id: 'done-before', status: 'completed' }),
    ]);
    mocks.apiGet.mockResolvedValue({
      run_id: 'finished', status: 'completed', finished_at: 1_762_905_600,
      node_statuses: [{ node_id: 'a', status: 'completed' }], execution_plan: ['a'],
    });
    renderHook(() => useWorkflowMessages());
    connectEvents(() => 'ws://host/ws');
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected', data: {} });
    expect(mocks.apiGet).not.toHaveBeenCalled();

    FakeWebSocket.latest().drop();
    await vi.advanceTimersByTimeAsync(1_000);
    FakeWebSocket.latest().open();

    await vi.waitFor(() => expect(getRuns()[0]).toMatchObject({
      status: 'completed', end_time: '2025-11-12T00:00:00.000Z',
      node_statuses: [{ node_id: 'a', status: 'completed' }],
    }));
    expect(mocks.apiGet).toHaveBeenCalledTimes(1);
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/finished');
  });
});

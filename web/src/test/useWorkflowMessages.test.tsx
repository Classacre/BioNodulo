import { act, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { closeEvents, connectEvents } from '../api/events';
import { useWorkflowMessages } from '../hooks/workflow/useWorkflowMessages';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { nodeDownloadKey, nodeDownloadProgressAtom } from '../state/runAtoms';
import { getRuns, setRuns } from '../state/runs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import type { NodeStatus, RunRecord } from '../types';
import { FakeWebSocket, installFakeWebSocket } from './helpers/fakeWebSocket';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', () => ({ apiGet: mocks.apiGet }));

/** The one toast a run left, if any. */
function runToast(runId: string) {
  return getNotificationsSnapshot().find(item => item.id === `run:${runId}`);
}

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

// Loaded on first use by the code under test; on a busy machine that alone can
// take longer than a test waits for what it does.
beforeAll(() => import('../features/runs/storedRun'));

beforeEach(() => {
  vi.clearAllMocks();
  setRuns([]);
  setLogs([]);
  runFeedback.reset();
  dismissAllNotifications();
  // The runs here were submitted by this editor, so their ends are announced.
  getDefaultStore().set(ownRunIdsAtom, new Set(['fast-run', 'stored', 'failed-run']));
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
    // The snapshot names the failed node, so the run's one toast does too.
    if (status === 'failed') await waitFor(() => expect(runToast('fast-run')?.title).toBe('normalize failed: Invalid counts'));
    else expect(runToast('fast-run')).toBeUndefined();
  });

  it('keeps the outputs and normalized statuses of the stored run', async () => {
    mocks.apiGet.mockResolvedValue({
      run_id: 'stored', status: 'failed', execution_plan: ['a', 'b', 'c'],
      node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'failed', error: 'Execution failed for b: bad' }],
      result: {
        node_results: {
          a: { status: 'completed', outputs: { value: 'hello', count: 3 } },
          b: { status: 'failed', error: 'Execution failed for b: bad' },
          c: { status: 'skipped_cancelled' },
        },
      },
    });
    const send = mountMessages();
    send({ type: 'queue_finish', data: { run_id: 'stored', status: 'failed' } });
    await waitFor(() => expect(getRuns()[0].node_statuses).toEqual([
      { node_id: 'a', status: 'completed' },
      { node_id: 'b', status: 'error', error: 'Execution failed for b: bad' },
      { node_id: 'c', status: 'skipped', skip_reason: 'upstream-failed' },
    ]));
    expect(getRuns()[0].node_outputs).toEqual({ a: { value: 'hello', count: 3 } });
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

  it('reads a failed run so completed upstream nodes stay completed', async () => {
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
    send({ type: 'queue_finish', data: { run_id: 'failed-run', status: 'failed' } });
    await waitFor(() => expect(getRuns()[0].node_statuses).toEqual([
      { node_id: 'input', status: 'completed' },
      { node_id: 'validate', status: 'error', error: 'BED coordinates contradict declaration' },
    ]));
    expect(getRuns()[0].status).toBe('error');
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/failed-run');
    // The events name only the run; the stored run then names the node.
    await waitFor(() => expect(runToast('failed-run')).toMatchObject({
      tone: 'error', title: 'validate failed: BED coordinates contradict declaration', expiresAt: null,
    }));
    expect(getNotificationsSnapshot()).toHaveLength(1);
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
      expect.objectContaining({ node_id: 'a', status: 'completed', started_at: expect.any(String), ended_at: expect.any(String) }),
      expect.objectContaining({ node_id: 'b', status: 'cached' }),
      expect.not.objectContaining({ skip_reason: expect.anything() }),
      expect.objectContaining({ node_id: 'd', status: 'skipped', skip_reason: 'bypassed' }),
      expect.objectContaining({ node_id: 'e', status: 'error', error: 'boom' }),
    ]);
    expect(getRuns()[0].node_statuses[2]).toMatchObject({ node_id: 'c', status: 'skipped' });
    flushLogs();
    expect(getDefaultStore().get(logsAtom).map(entry => [entry.node_id, entry.level])).toEqual([
      ['a', 'info'], ['a', 'success'], ['b', 'info'], ['c', 'warn'], ['d', 'warn'], ['e', 'error'],
    ]);
  });

  it('keeps capped node outputs from node_complete and stamps node times from the event', () => {
    setRuns([record({ run_id: 'r1' })]);
    const send = mountMessages();
    const long = 'x'.repeat(2500);
    const many = Object.fromEntries(Array.from({ length: 15 }, (_, index) => [`port${index}`, index]));
    send({ type: 'node_start', data: { run_id: 'r1', node_id: 'a', timestamp: '2026-11-12T10:00:00.000Z' } });
    send({ type: 'node_complete', data: { run_id: 'r1', node_id: 'a', outputs: { text: long, list: [1, 2] }, timestamp: '2026-11-12T10:00:02.000Z' } });
    send({ type: 'node_complete', data: { run_id: 'r1', node_id: 'b', outputs: many } });
    send({ type: 'node_skip', data: { run_id: 'r1', node_id: 'c', reason: 'skipped_cancelled' } });
    const run = getRuns()[0];
    expect(run.node_outputs.a).toEqual({ text: 'x'.repeat(2000), list: '[1,2]' });
    expect(Object.keys(run.node_outputs.b)).toHaveLength(12);
    expect(run.node_statuses[0]).toMatchObject({ started_at: '2026-11-12T10:00:00.000Z', ended_at: '2026-11-12T10:00:02.000Z' });
    expect(run.node_statuses[2]).toMatchObject({ node_id: 'c', status: 'skipped', skip_reason: 'upstream-failed' });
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
    send({ type: 'node_download_progress', data: { run_id: 'r', node_id: 'n', downloaded_bytes: 5, total_bytes: 10 } });
    expect(getDefaultStore().get(nodeDownloadProgressAtom)).toEqual({ [nodeDownloadKey('r', 'n')]: { downloaded: 5, total: 10, url: undefined } });
    send({ type: 'node_download_progress', data: { run_id: 'r', node_id: 'n', done: true } });
    expect(getDefaultStore().get(nodeDownloadProgressAtom)).toEqual({});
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

/** What the engine sends first on every connection when nothing waits or runs. */
const EMPTY_SNAPSHOT = { type: 'snapshot', v: 1, data: { timestamp: '2026-11-12T10:00:00+00:00', queue: { pending: [], running: [], max_concurrent: 1 } } };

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
    FakeWebSocket.latest().send(EMPTY_SNAPSHOT);

    await vi.waitFor(() => expect(getRuns()[0]).toMatchObject({
      status: 'completed', end_time: '2025-11-12T00:00:00.000Z',
      node_statuses: [{ node_id: 'a', status: 'completed' }],
    }));
    expect(mocks.apiGet).toHaveBeenCalledTimes(1);
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/finished');
  });

  it('turns the progress toast of a run that failed while the socket was down into its outcome', async () => {
    setRuns([record({ run_id: 'long', workflow_name: 'Calc', status: 'running', execution_plan: ['upper', 'math'] })]);
    renderHook(() => useWorkflowMessages());
    connectEvents(() => 'ws://host/ws');
    FakeWebSocket.latest().open();
    runFeedback.onSubmitted('long', 'Calc');
    FakeWebSocket.latest().send({ type: 'queue_start', data: { run_id: 'long' } });
    FakeWebSocket.latest().send({ type: 'node_start', data: { run_id: 'long', node_id: 'upper', progress: '1/2' } });
    await vi.advanceTimersByTimeAsync(1_500);
    expect(runToast('long')).toMatchObject({ tone: 'loading', title: 'Running Calc · 1 of 2 · upper' });

    mocks.apiGet.mockResolvedValue({
      run_id: 'long', status: 'failed', finished_at: 1_762_905_600, execution_plan: ['upper', 'math'],
      node_statuses: [
        { node_id: 'upper', status: 'completed' },
        { node_id: 'math', status: 'failed', error: 'Execution failed for math: Division by zero' },
      ],
    });
    FakeWebSocket.latest().drop();
    await vi.advanceTimersByTimeAsync(1_000);
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send(EMPTY_SNAPSHOT);

    await vi.waitFor(() => expect(runToast('long')).toMatchObject({ tone: 'error', title: 'math failed: Division by zero', expiresAt: null }));
    expect(getNotificationsSnapshot().filter(item => item.id.startsWith('run:'))).toHaveLength(1);
    expect(runFeedback.phaseOf('long')).toBe('failed');
  });

  it('ends the starting toast of a run that finished while the socket was down', async () => {
    setRuns([record({ run_id: 'offline', workflow_name: 'Strings', status: 'pending' })]);
    renderHook(() => useWorkflowMessages());
    connectEvents(() => 'ws://host/ws');
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected', data: {} });
    FakeWebSocket.latest().drop();
    runFeedback.onSubmitted('offline', 'Strings');
    await vi.advanceTimersByTimeAsync(1_500);
    expect(runToast('offline')).toMatchObject({ tone: 'loading', title: 'Starting Strings' });

    mocks.apiGet.mockResolvedValue({ run_id: 'offline', status: 'completed', node_statuses: [], execution_plan: [] });
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send(EMPTY_SNAPSHOT);

    await vi.waitFor(() => expect(runToast('offline')).toMatchObject({ tone: 'success', message: 'Strings' }));
    expect(runToast('offline')?.title).toMatch(/^Finished in /);
    expect(getNotificationsSnapshot().filter(item => item.id.startsWith('run:'))).toHaveLength(1);
  });

  it('gives the run error of a missed failure that names no node', async () => {
    setRuns([record({ run_id: 'crashed', workflow_name: 'Calc', status: 'running' })]);
    renderHook(() => useWorkflowMessages());
    connectEvents(() => 'ws://host/ws');
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send({ type: 'connected', data: {} });
    runFeedback.onSubmitted('crashed', 'Calc');
    FakeWebSocket.latest().send({ type: 'queue_start', data: { run_id: 'crashed' } });
    mocks.apiGet.mockResolvedValue({
      run_id: 'crashed', status: 'failed', node_statuses: [], execution_plan: [],
      result: { status: 'failed', error: 'Executor crashed\nTraceback' },
    });
    FakeWebSocket.latest().drop();
    await vi.advanceTimersByTimeAsync(1_000);
    FakeWebSocket.latest().open();
    FakeWebSocket.latest().send(EMPTY_SNAPSHOT);

    await vi.waitFor(() => expect(runToast('crashed')).toMatchObject({ tone: 'error', title: 'Calc failed: Executor crashed' }));
    expect(getNotificationsSnapshot().filter(item => item.id.startsWith('run:'))).toHaveLength(1);
  });
});

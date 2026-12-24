import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord } from '../types';
import { dismissAllNotifications, getNotificationsSnapshot, toast } from '../state/notifications';
import { getDefaultStore } from 'jotai';
import { ApiError } from '../api/client';
import { CANCELLED_RUNS_TOAST_ID, runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { foreignContent } from '../features/runs/foreignContent';
import { isOwnRunId, ownRunIdsAtom } from '../features/runs/runOwnership';
import { getRuns, setRuns, updateRun } from '../state/runs';
import {
  createCancelRunHandler,
  createCancelRunsHandler,
  createClearHistoryHandler,
  createClearQueueHandler,
  createDeleteHistoryEntryHandler,
  createLoadRunWorkflowHandler,
  createMoveRunHandler,
  createRetryRunHandler,
  runRecordsFromQueueAndHistory,
} from '../features/runs/runActions';

const mocks = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPost: vi.fn(),
  apiDelete: vi.fn(),
  cancelCloudRun: vi.fn(),
  confirmDialog: vi.fn(),
  logError: vi.fn(),
}));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: mocks.apiGet,
  apiPost: mocks.apiPost,
  apiDelete: mocks.apiDelete,
}));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  cancelCloudRun: mocks.cancelCloudRun,
}));
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(),
  confirmDialog: mocks.confirmDialog,
}));
vi.mock('../state/logging', () => ({ logError: mocks.logError }));


function run(patch: Partial<RunRecord> = {}): RunRecord {
  return { run_id: 'run', status: 'pending', workflow_name: 'Synthetic draft', node_statuses: [], node_outputs: {},
    execution_plan: [], previews: {}, artifacts: {}, ...patch } as RunRecord;
}

let toastSpies: Record<'success' | 'info' | 'warning' | 'error', ReturnType<typeof vi.spyOn>>;
beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  runFeedback.reset();
  dismissAllNotifications();
  mocks.confirmDialog.mockResolvedValue(true);
  toastSpies = {
    success: vi.spyOn(toast, 'success'),
    info: vi.spyOn(toast, 'info'),
    warning: vi.spyOn(toast, 'warning'),
    error: vi.spyOn(toast, 'error'),
  };
});
afterEach(() => {
  vi.restoreAllMocks();
  setRuns([]);
  getDefaultStore().set(ownRunIdsAtom, new Set<string>());
});

describe('startup queue and history', () => {
  const record = (run_id: string, status: string) => ({ run_id, status, node_statuses: [], execution_plan: [], previews: {}, artifacts: {} });

  it('lists active runs first and skips history entries already in the queue', () => {
    const runs = runRecordsFromQueueAndHistory(
      { pending: [], running: [record('active', 'running')] },
      { history: [record('active', 'completed'), { ...record('done', 'completed'), workflow_name: 'Named' }] },
      'Untitled',
    );
    expect(runs.map(item => [item.run_id, item.status, item.workflow_name])).toEqual([
      ['active', 'running', 'Untitled'],
      ['done', 'completed', 'Named'],
    ]);
    expect(runs[0].node_outputs).toEqual({});
  });

  it('keeps the workflow each run was submitted from, when the engine knows it', () => {
    const runs = runRecordsFromQueueAndHistory(
      { pending: [{ ...record('waiting', 'pending'), workflow_id: 'wf-open' }] },
      { history: [{ ...record('agent', 'completed'), workflow_id: null }] },
      'Untitled',
    );
    expect(runs.map(item => [item.run_id, item.workflow_id])).toEqual([['waiting', 'wf-open'], ['agent', undefined]]);
  });

  it('gives a retried run the workflow of the run it repeats, as a run of this person', async () => {
    mocks.apiPost.mockResolvedValue({ run_id: 'again' });
    const retry = createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() });
    await retry(run({ run_id: 'first', workflow_id: 'wf-open', status: 'error' }));
    expect(getRuns()).toEqual([expect.objectContaining({ run_id: 'again', workflow_id: 'wf-open', status: 'pending' })]);
    // Retried here, so Stop and the run messages treat it as own, whoever ran the first one.
    expect(isOwnRunId('again')).toBe(true);
    expect(runFeedback.phaseOf('again')).toBe('queued');
  });

  it('says why the engine refused a retry: its message and the first three errors', async () => {
    const errors = ['Edge from a', 'Edge into b', 'Node c missing', 'Node d missing'];
    mocks.apiPost.mockRejectedValue(new ApiError('HTTP 422 Unprocessable Entity', 422, 'Unprocessable Entity', {
      detail: { message: 'The workflow is not valid: fix these before running it', errors, node_errors: {}, graph_errors: [] },
    }));
    const retry = createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() });

    expect(await retry(run({ run_id: 'stored', status: 'error' }))).toBeUndefined();

    expect(toastSpies.error).toHaveBeenCalledExactlyOnceWith('Could not retry run', {
      message: 'The workflow is not valid: fix these before running it: Edge from a; Edge into b; Node c missing',
    });
    expect(getRuns()).toEqual([]);
  });

  it('shows any other failed retry as its own text', async () => {
    mocks.apiPost.mockRejectedValue(new ApiError('HTTP 404 Not Found', 404, 'Not Found', { detail: "Run 'gone' not found" }));
    await createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() })(run({ run_id: 'gone' }));
    expect(toastSpies.error).toHaveBeenCalledExactlyOnceWith('Could not retry run', { message: 'HTTP 404 Not Found' });
  });

  it('says that a retry failed when the engine does not answer, without the file that reads refusals', async () => {
    // That file comes from the same engine, so it cannot be loaded either.
    vi.doMock('../features/runs/runRefusal', () => { throw new TypeError('Failed to fetch dynamically imported module'); });
    try {
      mocks.apiPost.mockRejectedValue(new TypeError('Failed to fetch'));
      expect(await createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() })(run())).toBeUndefined();
      expect(toastSpies.error).toHaveBeenCalledExactlyOnceWith('Could not retry run', { message: 'Failed to fetch' });
    } finally {
      vi.doUnmock('../features/runs/runRefusal');
    }
  });

  it('drops a payload that fails validation instead of mapping it', () => {
    expect(runRecordsFromQueueAndHistory({ not: 'a list' }, { history: [record('done', 'completed')] }, 'Untitled').map(item => item.run_id))
      .toEqual(['done']);
    expect(runRecordsFromQueueAndHistory({ running: [{ status: 'running' }] }, null, 'Untitled')).toEqual([]);
    expect(runRecordsFromQueueAndHistory(null, null, 'Untitled')).toEqual([]);
  });
});

describe('run cancellation', () => {
  it('cancels cloud runs through the website', async () => {
    const updateRun = vi.fn();
    await createCancelRunHandler({ updateRun })(run({ options: { cloud: true } } as Partial<RunRecord>));
    expect(mocks.cancelCloudRun).toHaveBeenCalledExactlyOnceWith('run');
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(updateRun).toHaveBeenCalledWith('run', expect.objectContaining({ status: 'cancelled' }));
    // The run's own toast says so; the socket's later cancel event cannot add a second one.
    runFeedback.onRunEvent('queue_cancel', { run_id: 'run' });
    expect(getNotificationsSnapshot().map(item => [item.id, item.title])).toEqual([['run:run', 'Run cancelled']]);
  });

  it('cancels local runs through the local queue', async () => {
    const updateRun = vi.fn();
    await createCancelRunHandler({ updateRun })(run({ run_id: 'run/1' }));
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/run%2F1/cancel');
    expect(mocks.cancelCloudRun).not.toHaveBeenCalled();
    expect(updateRun).toHaveBeenCalledWith('run/1', expect.objectContaining({ status: 'cancelled' }));
  });

  it('does nothing when the user declines', async () => {
    mocks.confirmDialog.mockResolvedValue(false);
    const updateRun = vi.fn();
    await createCancelRunHandler({ updateRun })(run());
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(updateRun).not.toHaveBeenCalled();
  });

  it('cancels without asking when told not to confirm', async () => {
    const updateRun = vi.fn();
    await createCancelRunHandler({ updateRun })(run({ run_id: 'quick' }), { confirm: false });
    expect(mocks.confirmDialog).not.toHaveBeenCalled();
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/quick/cancel');
    expect(updateRun).toHaveBeenCalledWith('quick', expect.objectContaining({ status: 'cancelled' }));
  });

  it.each([
    ['completed', 'completed', false],
    ['error', 'error', false],
    ['cancelled', 'cancelled', true],
    ['running', 'cancelled', true],
  ] as const)('a cloud run that is %s when the cancel answers is %s in the list', async (meanwhile, shown, told) => {
    const cloudRun = run({ status: 'running', options: { cloud: true } });
    setRuns([cloudRun]);
    // The website answers a cancel of a run that is over with success as well.
    mocks.cancelCloudRun.mockImplementation(async () => {
      updateRun('run', { status: meanwhile });
      return { runId: 'run', status: 'cancelled' };
    });

    await createCancelRunHandler({ updateRun })(cloudRun, { confirm: false });

    expect(getRuns().map(item => item.status)).toEqual([shown]);
    expect(getNotificationsSnapshot().map(item => item.title)).toEqual(told ? ['Run cancelled'] : []);
  });
});

describe('cancelling several runs at once', () => {
  const titles = () => getNotificationsSnapshot().map(item => [item.id, item.title]);

  it('says once how many runs were cancelled, also when the socket reports a cancel first', async () => {
    const updateRun = vi.fn();
    for (const runId of ['r3', 'r2', 'r1']) runFeedback.onSubmitted(runId, 'Calc');
    // The engine announces the first cancel before its request has answered.
    mocks.apiPost.mockImplementation(async (path: string) => {
      if (path === '/api/queue/r3/cancel') runFeedback.onRunEvent('queue_cancel', { run_id: 'r3' });
      return {};
    });

    await createCancelRunsHandler({ updateRun })(
      ['r3', 'r2', 'r1'].map(runId => run({ run_id: runId, workflow_name: 'Calc' })),
    );

    expect(mocks.apiPost.mock.calls.map(([path]) => path)).toEqual(['/api/queue/r3/cancel', '/api/queue/r2/cancel', '/api/queue/r1/cancel']);
    expect(updateRun).toHaveBeenCalledTimes(3);
    expect(titles()).toEqual([[CANCELLED_RUNS_TOAST_ID, '3 runs cancelled']]);
    expect(getNotificationsSnapshot()[0].message).toBe('Calc');
    expect(['r3', 'r2', 'r1'].map(runId => runFeedback.phaseOf(runId))).toEqual(['cancelled', 'cancelled', 'cancelled']);
    // Late socket events add nothing.
    runFeedback.onRunEvent('queue_finish', { run_id: 'r1', status: 'cancelled' });
    expect(titles()).toEqual([[CANCELLED_RUNS_TOAST_ID, '3 runs cancelled']]);
  });

  it('counts only the runs it could cancel, and keeps following the others', async () => {
    runFeedback.onSubmitted('kept', 'Calc');
    mocks.apiPost.mockImplementation(async (path: string) => {
      if (path === '/api/queue/kept/cancel') throw new Error('offline');
      return {};
    });

    await createCancelRunsHandler({ updateRun: vi.fn() })(
      [run({ run_id: 'kept' }), run({ run_id: 'gone' })],
    );

    expect(toastSpies.error).toHaveBeenCalledOnce();
    expect(titles()).toContainEqual([CANCELLED_RUNS_TOAST_ID, '1 run cancelled']);
    expect(runFeedback.phaseOf('kept')).toBe('queued');
    // The run that is still going gets its own end as usual.
    runFeedback.onRunEvent('queue_cancel', { run_id: 'kept' });
    expect(titles()).toContainEqual([runToastId('kept'), 'Run cancelled']);
  });

  it('gives a single run the usual message', async () => {
    await createCancelRunsHandler({ updateRun: vi.fn() })([run({ run_id: 'only' })]);
    expect(mocks.confirmDialog).not.toHaveBeenCalled();
    expect(titles()).toEqual([[runToastId('only'), 'Run cancelled']]);
  });
});

describe('queue and history actions', () => {
  it('use the /api paths of the engine', async () => {
    // The list is newest first, so the last one starts first.
    const runs = [run({ run_id: 'third' }), run({ run_id: 'second' }), run({ run_id: 'first' })];
    let listed = runs;
    mocks.apiPost.mockResolvedValue({});
    mocks.apiDelete.mockResolvedValue({});
    await createMoveRunHandler({ getRuns: () => runs, setRuns: update => { listed = update(listed); } })(runs[1], 'up');
    expect(listed.map(item => item.run_id)).toEqual(['third', 'first', 'second']);
    await createMoveRunHandler({ getRuns: () => runs, setRuns: vi.fn() })(runs[0], 'down');
    await createClearHistoryHandler({ setRuns: vi.fn() })();
    await createDeleteHistoryEntryHandler({ setRuns: vi.fn() })(run({ run_id: 'a/b' }));
    expect(mocks.apiPost.mock.calls).toEqual([
      ['/api/queue/reorder', { run_id: 'second', index: 0 }],
      ['/api/history/clear'],
    ]);
    expect(mocks.apiDelete).toHaveBeenCalledExactlyOnceWith('/api/history/a%2Fb');
  });
});

describe('clearing the queue', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('ends the messages of the cleared runs and keeps a cloud run that waits for its machine, leaving only "Queue cleared"', async () => {
    vi.useFakeTimers();
    mocks.apiPost.mockResolvedValue({});
    runFeedback.onSubmitted('waiting', 'Waiting run');
    runFeedback.onSubmitted('active', 'Active run');
    vi.advanceTimersByTime(1_500);
    expect(getNotificationsSnapshot().map(item => item.id).sort()).toEqual(['run:active', 'run:waiting']);
    const runs = [
      run({ run_id: 'waiting', status: 'pending' }),
      run({ run_id: 'active', status: 'running' }),
      run({ run_id: 'cloud', status: 'pending', options: { cloud: true } } as Partial<RunRecord>),
    ];
    const onCleared = vi.spyOn(runFeedback, 'onCleared');
    const setRuns = vi.fn((update: (previous: RunRecord[]) => RunRecord[]) => update(runs));

    await createClearQueueHandler({ getRuns: () => runs, setRuns })();

    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/clear');
    expect(onCleared).toHaveBeenCalledExactlyOnceWith(['waiting']);
    expect(onCleared.mock.invocationCallOrder[0]).toBeLessThan(setRuns.mock.invocationCallOrder[0]);
    expect(setRuns.mock.results[0].value.map((item: RunRecord) => item.run_id)).toEqual(['active', 'cloud']);
    expect(runFeedback.phaseOf('waiting')).toBe('cancelled');
    expect(getNotificationsSnapshot().map(item => [item.id.startsWith('run:') ? item.id : 'other', item.title]))
      .toEqual([['other', 'Queue cleared'], ['run:active', 'Starting Active run']]);
  });

  it('leaves the runs alone when the server could not clear the queue', async () => {
    mocks.apiPost.mockRejectedValue(new Error('offline'));
    runFeedback.onSubmitted('waiting', 'Waiting run');
    await createClearQueueHandler({ getRuns: () => [run({ run_id: 'waiting' })], setRuns: vi.fn() })();
    expect(runFeedback.phaseOf('waiting')).toBe('queued');
  });
});

describe('clearing the history', () => {
  it('forgets the finished runs of this computer and keeps every cloud run', async () => {
    mocks.apiPost.mockResolvedValue({});
    const runs = [
      run({ run_id: 'done', status: 'completed' }), run({ run_id: 'going', status: 'running' }),
      run({ run_id: 'cloud', status: 'completed', options: { cloud: true } }),
    ];
    const setRuns = vi.fn((update: (previous: RunRecord[]) => RunRecord[]) => update(runs));
    await createClearHistoryHandler({ setRuns })();
    expect(setRuns.mock.results[0].value.map((item: RunRecord) => item.run_id)).toEqual(['going', 'cloud']);
  });
});

describe('queue and history action failures', () => {
  const failure = new Error('offline');
  const cases: Array<[string, () => Promise<void>]> = [
    ['app.queue.cancel', () => createCancelRunHandler({ updateRun: vi.fn() })(run())],
    ['app.run.loadWorkflow', () => createLoadRunWorkflowHandler({ openCloudWorkflow: vi.fn(),
      pollCloudRun: vi.fn(), addWorkflow: vi.fn(), editorMode: false, canvasRef: { current: null } })(run())],
    ['app.run.retry', () => createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() })(run())],
    ['app.queue.reorder', () => createMoveRunHandler({ setRuns: vi.fn(),
      getRuns: () => [run({ run_id: 'run' }), run({ run_id: 'first' })] })(run(), 'up')],
    ['app.queue.clear', () => createClearQueueHandler({ getRuns: () => [run()], setRuns: vi.fn() })()],
    ['app.history.clear', () => createClearHistoryHandler({ setRuns: vi.fn() })()],
    ['app.history.delete', () => createDeleteHistoryEntryHandler({ setRuns: vi.fn() })(run())],
  ];

  it.each(cases)('logs %s with a stable scope and shows an error toast', async (scope, act) => {
    mocks.apiGet.mockRejectedValue(failure);
    mocks.apiPost.mockRejectedValue(failure);
    mocks.apiDelete.mockRejectedValue(failure);
    await act();
    expect(mocks.logError).toHaveBeenCalledExactlyOnceWith(scope, failure);
    expect(toastSpies.error).toHaveBeenCalledOnce();
  });
});

describe('opening the workflow of a run on this computer', () => {
  beforeEach(() => { localStorage.clear(); foreignContent.reload(); });
  const steps = [{ id: 'cmd', type: 'generic_command', position: [0, 0], params: { command: 'echo hi' } }];
  const load = (patch: Partial<Parameters<typeof createLoadRunWorkflowHandler>[0]> = {}, item = run()) => createLoadRunWorkflowHandler({
    openCloudWorkflow: vi.fn().mockResolvedValue(true), pollCloudRun: vi.fn(), addWorkflow: () => 'opened', editorMode: false,
    canvasRef: { current: null }, ...patch,
  })(item);

  it('marks the tab it opened, under the id the tab got, before the canvas is framed', async () => {
    mocks.apiGet.mockResolvedValue({ workflow: { id: 'stored', name: 'QC', nodes: steps, edges: [] } });
    const frameWorkflow = vi.fn(() => expect(foreignContent.has('opened')).toBe(true));
    await load({ canvasRef: { current: { frameWorkflow } } });
    expect(frameWorkflow).toHaveBeenCalledExactlyOnceWith('opened');
    expect(foreignContent.has('opened')).toBe(true);
    expect(foreignContent.has('stored')).toBe(false);
    expect(toastSpies.success).toHaveBeenCalledOnce();
  });

  it('marks nothing when there is nothing to run, when loading fails, and for the team\'s workflow of a cloud run', async () => {
    mocks.apiGet.mockResolvedValueOnce({ workflow: { id: 'stored', name: 'QC', nodes: [], edges: [] } });
    await load();
    mocks.apiGet.mockRejectedValueOnce(new Error('offline'));
    await load();
    await load({}, run({ workflow_id: 'saved', options: { cloud: true } } as Partial<RunRecord>));
    expect(['opened', 'stored', 'saved'].filter(id => foreignContent.has(id))).toEqual([]);
  });
});

describe('opening the workflow of a cloud run', () => {
  const handlers = {
    handleLoadRunWorkflow: (deps: { openCloudWorkflow: () => Promise<boolean>; pollCloudRun: () => void }) =>
      createLoadRunWorkflowHandler({ addWorkflow: vi.fn(), editorMode: true, canvasRef: { current: null }, ...deps }),
    handleRetryRun: (deps: { openCloudWorkflow: () => Promise<boolean>; pollCloudRun: () => void }) =>
      createRetryRunHandler({ ...deps }),
  };

  it.each(Object.keys(handlers) as Array<keyof typeof handlers>)('%s does not claim success or adopt a run after a failed/stale opener', async name => {
    const openCloudWorkflow = vi.fn().mockResolvedValue(false);
    const pollCloudRun = vi.fn();
    const callback = handlers[name]({ openCloudWorkflow, pollCloudRun });
    await callback(run({ workflow_id: 'saved', options: { cloud: true } } as Partial<RunRecord>));
    expect(openCloudWorkflow).toHaveBeenCalledExactlyOnceWith('saved');
    expect(pollCloudRun).not.toHaveBeenCalled();
    expect(toastSpies.success).not.toHaveBeenCalled();
    expect(toastSpies.info).not.toHaveBeenCalled();
    expect(toastSpies.error).toHaveBeenCalledOnce();
    expect(mocks.logError).toHaveBeenCalledOnce();
    expect(mocks.apiPost).not.toHaveBeenCalled();
  });

  it.each(Object.keys(handlers) as Array<keyof typeof handlers>)('%s preserves read-only monitoring and feedback after an actual open', async name => {
    const openCloudWorkflow = vi.fn().mockResolvedValue(true);
    const pollCloudRun = vi.fn();
    const callback = handlers[name]({ openCloudWorkflow, pollCloudRun });
    await callback(run({ workflow_id: 'saved', options: { cloud: true } } as Partial<RunRecord>));
    expect(openCloudWorkflow).toHaveBeenCalledExactlyOnceWith('saved');
    expect(pollCloudRun).toHaveBeenCalledOnce();
    expect(name === 'handleLoadRunWorkflow' ? toastSpies.success : toastSpies.info).toHaveBeenCalledOnce();
    expect(toastSpies.error).not.toHaveBeenCalled();
    expect(mocks.logError).not.toHaveBeenCalled();
    expect(mocks.apiPost).not.toHaveBeenCalled();
  });
});

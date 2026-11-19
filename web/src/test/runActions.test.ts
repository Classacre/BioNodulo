import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord } from '../types';
import type { ConsoleActionCopy } from '../utils/consoleActionCopy';
import { dismissAllNotifications, getNotificationsSnapshot, toast } from '../state/notifications';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { isOwnRunId } from '../features/runs/runOwnership';
import {
  createCancelRunHandler,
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

const copy = {
  cancelRunDialog: () => ({ message: 'Cancel?' }),
  clearQueueDialog: () => ({ message: 'Clear queue?' }),
  clearHistoryDialog: () => ({ message: 'Clear history?' }),
  loadedRunWorkflowName: () => 'Loaded run',
  retryWorkflowName: () => 'Retry',
  toast: { workflowLoadedFromRun: 'Loaded', retryQueued: 'Queued', queueCleared: 'Queue cleared', historyCleared: 'History cleared' },
  error: {
    noRunWorkflowSnapshot: 'No workflow', couldNotCancelRun: 'Could not cancel', couldNotLoadWorkflow: 'Could not load',
    couldNotRetryRun: 'Could not retry', couldNotReorderQueue: 'Could not reorder', couldNotClearQueue: 'Could not clear queue',
    couldNotClearHistory: 'Could not clear history', couldNotDeleteRun: 'Could not delete',
  },
} as unknown as ConsoleActionCopy;
const t = ((key: string) => key) as unknown as TFunction;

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
afterEach(() => { vi.restoreAllMocks(); });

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
    const addRun = vi.fn();
    mocks.apiPost.mockResolvedValue({ run_id: 'again' });
    const retry = createRetryRunHandler({
      consoleActionCopy: copy, t, addRun, openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn(),
    });
    await retry(run({ run_id: 'first', workflow_id: 'wf-open', status: 'error' }));
    expect(addRun).toHaveBeenCalledWith(expect.objectContaining({ run_id: 'again', workflow_id: 'wf-open', status: 'pending' }));
    // Retried here, so Stop and the run messages treat it as own, whoever ran the first one.
    expect(isOwnRunId('again')).toBe(true);
    expect(runFeedback.phaseOf('again')).toBe('queued');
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
    await createCancelRunHandler({ consoleActionCopy: copy, updateRun })(run({ options: { cloud: true } } as Partial<RunRecord>));
    expect(mocks.cancelCloudRun).toHaveBeenCalledExactlyOnceWith('run');
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(updateRun).toHaveBeenCalledWith('run', expect.objectContaining({ status: 'cancelled' }));
    // The run's own toast says so; the socket's later cancel event cannot add a second one.
    runFeedback.onRunEvent('queue_cancel', { run_id: 'run' });
    expect(getNotificationsSnapshot().map(item => [item.id, item.title])).toEqual([['run:run', 'Run cancelled']]);
  });

  it('cancels local runs through the local queue', async () => {
    const updateRun = vi.fn();
    await createCancelRunHandler({ consoleActionCopy: copy, updateRun })(run({ run_id: 'run/1' }));
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/run%2F1/cancel');
    expect(mocks.cancelCloudRun).not.toHaveBeenCalled();
    expect(updateRun).toHaveBeenCalledWith('run/1', expect.objectContaining({ status: 'cancelled' }));
  });

  it('does nothing when the user declines', async () => {
    mocks.confirmDialog.mockResolvedValue(false);
    const updateRun = vi.fn();
    await createCancelRunHandler({ consoleActionCopy: copy, updateRun })(run());
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(updateRun).not.toHaveBeenCalled();
  });

  it('cancels without asking when told not to confirm', async () => {
    const updateRun = vi.fn();
    await createCancelRunHandler({ consoleActionCopy: copy, updateRun })(run({ run_id: 'quick' }), { confirm: false });
    expect(mocks.confirmDialog).not.toHaveBeenCalled();
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/quick/cancel');
    expect(updateRun).toHaveBeenCalledWith('quick', expect.objectContaining({ status: 'cancelled' }));
  });
});

describe('clearing the queue', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('ends the messages of the cleared runs, leaving only "Queue cleared"', async () => {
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

    await createClearQueueHandler({ consoleActionCopy: copy, getRuns: () => runs, setRuns })();

    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/queue/clear');
    expect(onCleared).toHaveBeenCalledExactlyOnceWith(['waiting']);
    expect(onCleared.mock.invocationCallOrder[0]).toBeLessThan(setRuns.mock.invocationCallOrder[0]);
    expect(setRuns.mock.results[0].value.map((item: RunRecord) => item.run_id)).toEqual(['active']);
    expect(runFeedback.phaseOf('waiting')).toBe('cancelled');
    expect(getNotificationsSnapshot().map(item => [item.id.startsWith('run:') ? item.id : 'other', item.title]))
      .toEqual([['other', 'Queue cleared'], ['run:active', 'Starting Active run']]);
  });

  it('leaves the runs alone when the server could not clear the queue', async () => {
    mocks.apiPost.mockRejectedValue(new Error('offline'));
    runFeedback.onSubmitted('waiting', 'Waiting run');
    await createClearQueueHandler({ consoleActionCopy: copy, getRuns: () => [run({ run_id: 'waiting' })], setRuns: vi.fn() })();
    expect(runFeedback.phaseOf('waiting')).toBe('queued');
  });
});

describe('queue and history action failures', () => {
  const failure = new Error('offline');
  const cases: Array<[string, () => Promise<void>]> = [
    ['app.queue.cancel', () => createCancelRunHandler({ consoleActionCopy: copy, updateRun: vi.fn() })(run())],
    ['app.run.loadWorkflow', () => createLoadRunWorkflowHandler({ consoleActionCopy: copy, openCloudWorkflow: vi.fn(),
      pollCloudRun: vi.fn(), addWorkflow: vi.fn(), editorMode: false, canvasRef: { current: null } })(run())],
    ['app.run.retry', () => createRetryRunHandler({ consoleActionCopy: copy, openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn(),
      t, addRun: vi.fn() })(run())],
    ['app.queue.reorder', () => createMoveRunHandler({ consoleActionCopy: copy, setRuns: vi.fn(),
      getRuns: () => [run({ run_id: 'first' }), run({ run_id: 'run' })] })(run(), 'up')],
    ['app.queue.clear', () => createClearQueueHandler({ consoleActionCopy: copy, getRuns: () => [run()], setRuns: vi.fn() })()],
    ['app.history.clear', () => createClearHistoryHandler({ consoleActionCopy: copy, setRuns: vi.fn() })()],
    ['app.history.delete', () => createDeleteHistoryEntryHandler({ consoleActionCopy: copy, setRuns: vi.fn() })(run())],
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

describe('opening the workflow of a cloud run', () => {
  const handlers = {
    handleLoadRunWorkflow: (deps: { openCloudWorkflow: () => Promise<boolean>; pollCloudRun: () => void }) =>
      createLoadRunWorkflowHandler({ consoleActionCopy: copy, addWorkflow: vi.fn(), editorMode: true, canvasRef: { current: null }, ...deps }),
    handleRetryRun: (deps: { openCloudWorkflow: () => Promise<boolean>; pollCloudRun: () => void }) =>
      createRetryRunHandler({ consoleActionCopy: copy, t, addRun: vi.fn(), ...deps }),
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

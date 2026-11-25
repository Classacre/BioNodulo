// Every way a run is started in this editor makes it this person's: the Run
// button turns into Stop for it, Stop cancels it, and its end raises one
// message. A teammate's run of the same workflow gets none of that.

import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunOptions } from '../api/runs';
import { stopActiveRun } from '../commands/definitions/runControl';
import { runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { createRetryRunHandler } from '../features/runs/runActions';
import { isOwnRunId, ownRunIdsAtom } from '../features/runs/runOwnership';
import { activeRunAtom } from '../features/runs/runProgress';
import {
  claimAssistantRun,
  pendingRunRecord,
  submitWorkflowRun,
  type RunRequest,
  type RunSubmissionHost,
} from '../features/runs/runSubmission';
import { useQueueMode } from '../hooks/workflow/useQueueMode';
import { useWorkflowRuntimeArtifacts } from '../hooks/workflow/useWorkflowRuntimeArtifacts';
import i18n, { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { addRun, canvasRunScopeAtom, getRuns, setRuns, updateRun } from '../state/runs';
import type { RunRecord, Workflow } from '../types';
import { makeConsoleActionCopy } from '../utils/consoleActionCopy';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn(), apiPost: vi.fn(), cancelCloudRun: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: mocks.apiGet,
  apiPost: mocks.apiPost,
}));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  cancelCloudRun: mocks.cancelCloudRun,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const store = getDefaultStore();

const workflow: Workflow = {
  id: 'wf-open', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', groups: [], edges: [], outputs: {},
  nodes: [
    { id: 'reads_00000001', type: 'input_file', position: [0, 0], params: {} },
    { id: 'qc_00000002', type: 'fastqc', position: [200, 0], params: {} },
  ],
};

/** A host whose engine (or cloud runner) admits each run at once, as `<prefix>-<n>`. */
function host(prefix: string, { cloud = false, editorMode = false } = {}): RunSubmissionHost {
  let count = 0;
  return {
    editorMode,
    objectInfo: {},
    validate: async () => ({ valid: true, errors: [] }),
    resolve: async () => ({ execution_ready: true } as never),
    submit: async (_wf: Workflow, options: RunOptions) => {
      count += 1;
      return { run_id: `${prefix}-${count}`, status: 'pending', workflow_name: options.name, ...(cloud ? { cloud: true } : {}) } as RunRecord;
    },
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  };
}

const submit = (prefix: string, request: Partial<RunRequest>, options?: { cloud?: boolean; editorMode?: boolean }) =>
  submitWorkflowRun({ workflow, mode: options?.cloud ? 'cloud' : 'local', ...request }, host(prefix, options));

/** A run of the open workflow listed with everything known about it (a teammate's, read from the engine's queue). */
function listedByTheEngine(runId: string, patch: Partial<RunRecord> = {}): void {
  addRun(pendingRunRecord({ run_id: runId, workflow_id: workflow.id, workflow_name: workflow.name, execution_plan: [], ...patch }));
}

/**
 * A run the engine queued without the editor submitting it: its socket events
 * reach the run list first, and they do not name the workflow; the engine's
 * record of the run does.
 */
function queuedByTheEngine(runId: string): void {
  updateRun(runId, { status: 'running', start_time: new Date().toISOString() });
  mocks.apiGet.mockImplementation(async (path: string) => (path === `/api/runs/${runId}`
    ? { run_id: runId, status: 'running', workflow_id: workflow.id, workflow_name: workflow.name, execution_plan: ['qc_00000002'] }
    : {}));
}

/** Until the claim has read the engine's record of the run. */
const listedUnderItsWorkflow = (runId: string) => vi.waitFor(() => {
  expect(getRuns().find(run => run.run_id === runId)?.workflow_id).toBe(workflow.id);
});

const copy = () => makeConsoleActionCopy(i18n.t.bind(i18n));

interface Source {
  name: string;
  /** Starts the run the way that source does; resolves to its id. */
  start: () => Promise<string>;
  cloud?: boolean;
}

const SOURCES: Source[] = [
  { name: 'Run', start: async () => { await submit('run', {}); return 'run-1'; } },
  { name: 'Run selected nodes', start: async () => { await submit('selected', { targetNodes: ['qc_00000002'] }); return 'selected-1'; } },
  {
    name: 'a batch count',
    start: async () => {
      await submit('batch', { batch: 2 });
      expect(isOwnRunId('batch-2')).toBe(true);
      // The one that starts first is the one the Run button shows.
      return 'batch-1';
    },
  },
  {
    name: 'a batch from a sample sheet',
    start: async () => {
      await submit('sheet', { samples: [{ rowIndex: 0, name: 'Sample A', workflow, parameters: {} }] });
      return 'sheet-1';
    },
  },
  { name: 'Resume from a checkpoint', start: async () => { await submit('resume', { resumeCheckpoint: { node_id: 'qc_00000002' } }); return 'resume-1'; } },
  {
    name: 'the "On change" queue mode',
    start: async () => {
      const view = renderHook(({ contentKey }) => useQueueMode({
        contentKey, submitting: false, activeNodes: workflow.nodes, latestRun: undefined, activeWorkflowId: workflow.id,
        triggerRun: () => submit('change', {}),
      }), { initialProps: { contentKey: 'opened' } });
      act(() => view.result.current.setQueueMode('change'));
      view.rerender({ contentKey: 'edited' });
      await vi.waitFor(() => expect(getRuns().some(run => run.run_id === 'change-1')).toBe(true), { timeout: 4_000 });
      act(() => view.result.current.setQueueMode('manual'));
      view.unmount();
      return 'change-1';
    },
  },
  { name: 'Run on Cloud on the desktop', cloud: true, start: async () => { await submit('desktop-cloud', {}, { cloud: true }); return 'desktop-cloud-1'; } },
  {
    name: 'Run in the hosted editor',
    cloud: true,
    start: async () => { await submit('hosted', {}, { cloud: true, editorMode: true }); return 'hosted-1'; },
  },
  {
    name: 'Retry from the Runs panel',
    start: async () => {
      mocks.apiPost.mockImplementation(async (path: string) => (path.endsWith('/retry') ? { run_id: 'retried' } : {}));
      const failed = { ...pendingRunRecord({ run_id: 'failed-before', workflow_id: workflow.id, workflow_name: workflow.name, execution_plan: [] }), status: 'error' as const };
      await createRetryRunHandler({ consoleActionCopy: copy(), openCloudWorkflow: async () => true, pollCloudRun: vi.fn(), t: i18n.t.bind(i18n) })(failed);
      return 'retried';
    },
  },
  {
    name: 'Run again from the history',
    start: async () => {
      mocks.apiPost.mockImplementation(async (path: string) => (path.endsWith('/retry') ? { run_id: 'again' } : {}));
      const done = { ...pendingRunRecord({ run_id: 'done-before', workflow_id: workflow.id, workflow_name: workflow.name, execution_plan: [] }), status: 'completed' as const };
      await createRetryRunHandler({ consoleActionCopy: copy(), openCloudWorkflow: async () => true, pollCloudRun: vi.fn(), t: i18n.t.bind(i18n) })(done);
      return 'again';
    },
  },
  {
    name: 'the assistant\'s run_workflow in this editor\'s chat',
    start: async () => {
      queuedByTheEngine('assistant-run');
      claimAssistantRun({ type: 'tool_result', name: 'run_workflow', status: 'completed',
        result: { status: 'ok', result: { run_id: 'assistant-run', status: 'queued' } } }, workflow.name);
      await listedUnderItsWorkflow('assistant-run');
      return 'assistant-run';
    },
  },
  {
    name: 'the assistant\'s retry_run in this editor\'s chat',
    start: async () => {
      queuedByTheEngine('assistant-retry');
      claimAssistantRun({ type: 'tool_result', name: 'retry_run', status: 'completed',
        result: { status: 'ok', result: { retried_from: 'old', run_id: 'assistant-retry' } } }, workflow.name);
      await listedUnderItsWorkflow('assistant-retry');
      return 'assistant-retry';
    },
  },
  {
    name: 'Submit due triggers',
    start: async () => {
      queuedByTheEngine('trigger-run');
      mocks.apiPost.mockImplementation(async (path: string) => (path === '/workflow_triggers/evaluate' ? {
        due_schedule_triggers: [{ target_workflow: 'weekly-qc' }], due_schedule_count: 1,
        due_file_watch_triggers: [], due_file_watch_count: 0,
        submitted_runs: [
          { status: 'submitted', run_id: 'trigger-run', target_workflow: 'weekly-qc' },
          { status: 'skipped', run_id: 'not-submitted', reason: 'already_submitted' },
        ],
        submitted_run_count: 1, errors: [],
      } : {}));
      const view = renderHook(() => useWorkflowRuntimeArtifacts());
      await act(async () => { await view.result.current.evaluateWorkflowTriggers(undefined, { submitRuns: true }); });
      view.unmount();
      expect(isOwnRunId('not-submitted')).toBe(false);
      await listedUnderItsWorkflow('trigger-run');
      return 'trigger-run';
    },
  },
];

const toastsOf = (runId: string) => getNotificationsSnapshot().filter(item => item.id === runToastId(runId));
const cancelRequests = () => [
  ...mocks.apiPost.mock.calls.map(([path]) => String(path)).filter(path => path.endsWith('/cancel')),
  ...mocks.cancelCloudRun.mock.calls.map(([runId]) => `cloud:${String(runId)}`),
];

beforeEach(async () => {
  await setLanguage('en');
  mocks.apiGet.mockReset().mockResolvedValue({});
  mocks.apiPost.mockReset().mockResolvedValue({});
  mocks.cancelCloudRun.mockReset().mockResolvedValue({});
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
});

afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  localStorage.removeItem('bionodulo.queueMode');
});

describe.each(SOURCES)('a run started by $name', ({ start, cloud }) => {
  it('is this person\'s: the Run button is Stop for it, and Stop cancels it with one message', async () => {
    const runId = await start();
    expect(isOwnRunId(runId)).toBe(true);
    expect(store.get(activeRunAtom)?.run_id).toBe(runId);

    mocks.apiPost.mockReset().mockResolvedValue({});
    await stopActiveRun();

    expect(cancelRequests()).toContain(cloud ? `cloud:${runId}` : `/api/queue/${runId}/cancel`);
    expect(store.get(activeRunAtom)).toBeNull();
    const messages = getNotificationsSnapshot().filter(item => item.tone === 'info');
    expect(messages).toHaveLength(1);
    expect(messages[0].title).toMatch(/cancelled$/);
  });

  it('raises one message when it fails on its own', async () => {
    const runId = await start();
    runFeedback.onRunEvent('queue_start', { run_id: runId });
    runFeedback.onRunEvent('queue_error', { run_id: runId, error: 'Out of memory' });
    // A second report of the same end (a reconnect, a later poll) adds nothing.
    runFeedback.onRunEvent('queue_error', { run_id: runId, error: 'Out of memory' });

    const ends = toastsOf(runId);
    expect(ends).toHaveLength(1);
    expect(ends[0].tone).toBe('error');
    expect(ends[0].title).toMatch(/failed: Out of memory$/);
  });
});

describe('a run the engine queued for this person', () => {
  it('is listed as a run of the workflow it runs, without undoing what its events told', async () => {
    queuedByTheEngine('assistant-run');
    // Its end was heard before the engine's record was read.
    updateRun('assistant-run', { status: 'completed' });
    claimAssistantRun({ type: 'tool_result', name: 'run_workflow', status: 'completed',
      result: { status: 'ok', result: { run_id: 'assistant-run', status: 'queued' } } }, workflow.name);
    await listedUnderItsWorkflow('assistant-run');
    expect(getRuns()[0]).toMatchObject({ status: 'completed', workflow_name: 'RNA-seq QC', execution_plan: ['qc_00000002'] });
  });

  it('is listed when no event has reached the run list yet', async () => {
    mocks.apiGet.mockImplementation(async () => ({ run_id: 'early', status: 'pending', workflow_id: workflow.id, workflow_name: 'RNA-seq QC' }));
    claimAssistantRun({ type: 'tool_result', name: 'run_workflow', status: 'completed',
      result: { status: 'ok', result: { run_id: 'early', status: 'queued' } } }, workflow.name);
    await listedUnderItsWorkflow('early');
    expect(store.get(activeRunAtom)?.run_id).toBe('early');
  });
});

describe('a run of the open workflow that a teammate started', () => {
  it('is not this person\'s: the Run button stays Run, Stop leaves it, its end raises nothing', async () => {
    listedByTheEngine('teammate-run', { status: 'running' });
    expect(isOwnRunId('teammate-run')).toBe(false);
    expect(store.get(activeRunAtom)).toBeNull();

    await stopActiveRun();
    expect(cancelRequests()).toEqual([]);

    runFeedback.onRunEvent('queue_start', { run_id: 'teammate-run' });
    runFeedback.onRunEvent('queue_error', { run_id: 'teammate-run', error: 'Out of memory' });
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('is not made this person\'s by an assistant tool that only reads runs', () => {
    claimAssistantRun({ type: 'tool_result', name: 'get_run_status', status: 'completed',
      result: { status: 'ok', result: { run_id: 'teammate-run' } } }, workflow.name);
    claimAssistantRun({ type: 'tool_result', name: 'run_workflow', status: 'error',
      result: { status: 'error', error: 'refused', result: { run_id: 'refused-run' } } }, workflow.name);
    expect(isOwnRunId('teammate-run')).toBe(false);
    expect(isOwnRunId('refused-run')).toBe(false);
  });
});

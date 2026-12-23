import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunSnapshot } from '@bionodulo/contract';
import { PROGRESS_DELAY_MS, runFeedback, runToastId, type RunFeedbackHost } from '../features/runFeedback/runFeedback';
import { createCloudRunPoller } from '../features/runs/pollCloudRun';
import { ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import i18n from '../i18n';
import { rightDockAtom, runsDrawerOpenAtom } from '../features/layout/dockLayout';
import { consoleOpenAtom } from '../state/layoutAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { getRuns, setRuns, updateRun as updateStoredRun } from '../state/runs';
import type { RunRecord } from '../types';

const { getCloudRunForPolling, call } = vi.hoisted(() => ({ getCloudRunForPolling: vi.fn(), call: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  getCloudRunForPolling,
  // The event log of a worker older than step events: the run is followed by its log text.
  getRunEventPage: async () => ({ events: [] }),
  call,
}));

const store = getDefaultStore();
const now = Date.parse('2026-11-19T10:00:00Z');

function snapshot(runId: string, patch: Partial<RunSnapshot> = {}): RunSnapshot {
  return {
    id: runId, workflowId: 'wf-cloud', status: 'queued', logs: '',
    workflowContext: { schemaVersion: 1, workflowName: 'Cloud QC', executionNodeIds: ['reads', 'qc'] },
    createdAt: new Date(now).toISOString(), errorMessage: null, completedAt: null,
    durationMs: null, creditsUsed: null, outputLocation: null, ...patch,
  };
}

function cloudRun(runId: string): RunRecord {
  return {
    run_id: runId, workflow_id: 'wf-cloud', workflow_name: 'Cloud QC', status: 'pending',
    execution_plan: ['reads', 'qc'], node_statuses: [], node_outputs: {}, previews: {}, artifacts: {},
    start_time: new Date(now).toISOString(), options: { cloud: true },
  };
}

function setup() {
  const pollers = { current: new Map<string, () => void>() };
  const poll = createCloudRunPoller({
    cloudRunPollers: pollers,
    cloudRunPollGeneration: { current: 0 },
    setLogs: vi.fn(),
    updateRun: updateStoredRun,
    addLog: vi.fn(),
    t: i18n.getFixedT('en'),
    teamId: 'team-a',
  });
  return { poll, stop: () => { for (const cancel of pollers.current.values()) cancel(); pollers.current.clear(); } };
}

const toastsOf = (runId: string) => getNotificationsSnapshot().filter(item => item.id === runToastId(runId));

let host: RunFeedbackHost;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(now);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  getCloudRunForPolling.mockReset();
  call.mockReset().mockResolvedValue({ outputs: [] });
  host = { nodeTitle: () => undefined, showNode: vi.fn(), showResults: vi.fn(), showConsole: vi.fn() };
  runFeedback.setHost(host);
  store.set(consoleOpenAtom, false);
  store.set(rightDockAtom, null);
});

afterEach(() => {
  runFeedback.setHost(null);
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  store.set(ownRunIdsAtom, new Set<string>());
  vi.clearAllTimers();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('a cloud run reports its end like a local run', () => {
  it('fails before its first node with one failure toast that leads to the reason, and a second poll adds none', async () => {
    const { poll, stop } = setup();
    setRuns([cloudRun('run-fail')]);
    runFeedback.onSubmitted('run-fail', 'Cloud QC');
    getCloudRunForPolling.mockResolvedValue(snapshot('run-fail', {
      status: 'failed', errorMessage: 'Dependency install failed: conda could not solve the environment',
    }));

    poll('run-fail');
    await vi.advanceTimersByTimeAsync(0);

    const [toast, ...others] = toastsOf('run-fail');
    expect(others).toEqual([]);
    expect(toast.tone).toBe('error');
    expect(toast.title).toBe('Cloud QC failed: Dependency install failed: conda could not solve the environment');
    // No node carries the error, so the log is where the rest of it is.
    expect(toast.actions.map(action => action.label)).toEqual(['Show log', 'Copy error']);
    toast.actions[0].onClick(toast.id);
    // The console opens on this run's lines.
    expect(host.showConsole).toHaveBeenCalledExactlyOnceWith('run-fail', undefined);
    expect(runFeedback.phaseOf('run-fail')).toBe('failed');

    // The poller is asked about the run again (a reload of the run list, a
    // workflow opened from it): the run already reported its end.
    poll('run-fail');
    await vi.advanceTimersByTimeAsync(0);
    expect(toastsOf('run-fail')).toHaveLength(1);
    expect(getNotificationsSnapshot().filter(item => item.tone === 'error')).toHaveLength(1);
    stop();
  });

  it('reports a failure without a reason with a way to the log', async () => {
    const { poll, stop } = setup();
    setRuns([cloudRun('run-silent')]);
    runFeedback.onSubmitted('run-silent', 'Cloud QC');
    getCloudRunForPolling.mockResolvedValue(snapshot('run-silent', { status: 'interrupted' }));

    poll('run-silent');
    await vi.advanceTimersByTimeAsync(0);

    const [toast] = toastsOf('run-silent');
    expect(toast.title).toBe('Cloud QC failed');
    expect(toast.actions.map(action => action.label)).toEqual(['Show log']);
    stop();
  });

  it('goes from starting to running to finished, and opens nothing by itself', async () => {
    const { poll, stop } = setup();
    setRuns([cloudRun('run-ok')]);
    runFeedback.onSubmitted('run-ok', 'Cloud QC');
    getCloudRunForPolling.mockResolvedValue(snapshot('run-ok'));
    poll('run-ok');
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    // A cloud run waits for its own worker, not for the runs ahead of it.
    expect(toastsOf('run-ok')[0].title).toBe('Starting Cloud QC');

    getCloudRunForPolling.mockResolvedValue(snapshot('run-ok', { status: 'running', logs: '[t] INFO: reads started [node:reads]' }));
    await vi.advanceTimersByTimeAsync(10_000);
    expect(runFeedback.phaseOf('run-ok')).toBe('running');
    expect(toastsOf('run-ok')[0].title).toBe('Running Cloud QC');

    getCloudRunForPolling.mockResolvedValue(snapshot('run-ok', { status: 'completed', completedAt: new Date(now + 60_000).toISOString() }));
    await vi.advanceTimersByTimeAsync(10_000);
    const [toast] = toastsOf('run-ok');
    expect(toast.tone).toBe('success');
    expect(toast.title).toMatch(/^Finished in /);
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(runsDrawerOpenAtom)).toBe(false);
    stop();
  });

  it('reports a cancelled cloud run as cancelled', async () => {
    const { poll, stop } = setup();
    setRuns([cloudRun('run-cancel')]);
    runFeedback.onSubmitted('run-cancel', 'Cloud QC');
    getCloudRunForPolling.mockResolvedValue(snapshot('run-cancel', { status: 'cancelled' }));
    poll('run-cancel');
    await vi.advanceTimersByTimeAsync(0);
    const [toast] = toastsOf('run-cancel');
    expect(toast.tone).toBe('info');
    expect(toast.title).toBe('Run cancelled');
    stop();
  });

  it('says nothing about a run that was already over when it was first polled', async () => {
    const { poll, stop } = setup();
    setRuns([cloudRun('run-old')]);
    getCloudRunForPolling.mockResolvedValue(snapshot('run-old', { status: 'failed', errorMessage: 'old failure' }));
    poll('run-old');
    await vi.advanceTimersByTimeAsync(0);
    expect(toastsOf('run-old')).toEqual([]);
    expect(runFeedback.phaseOf('run-old')).toBeUndefined();
    stop();
  });

  it('reports the failure of an own run it watched going, though another page submitted it', async () => {
    const { poll, stop } = setup();
    // Another page of this browser profile submitted it before this one restored the team's runs.
    rememberOwnRun('run-restored');
    setRuns([cloudRun('run-restored')]);
    getCloudRunForPolling.mockResolvedValue(snapshot('run-restored', { status: 'running', logs: 'Worker callback received' }));
    poll('run-restored');
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    // It is own, so it has its progress message as if this page had submitted it.
    expect(toastsOf('run-restored').map(item => item.tone)).toEqual(['loading']);

    getCloudRunForPolling.mockResolvedValue(snapshot('run-restored', { status: 'failed', errorMessage: 'Out of memory' }));
    await vi.advanceTimersByTimeAsync(10_000);
    const [toast] = toastsOf('run-restored');
    expect(toast.tone).toBe('error');
    expect(toast.title).toBe('Cloud QC failed: Out of memory');
    stop();
  });

  it('says nothing when a teammate\'s restored run fails, and the run list still shows it', async () => {
    const { poll, stop } = setup();
    setRuns([cloudRun('run-teammate')]);
    getCloudRunForPolling.mockResolvedValue(snapshot('run-teammate', { status: 'running', logs: 'Worker callback received' }));
    poll('run-teammate');
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);

    getCloudRunForPolling.mockResolvedValue(snapshot('run-teammate', { status: 'failed', errorMessage: 'Out of memory' }));
    await vi.advanceTimersByTimeAsync(10_000);

    expect(getRuns()[0]).toMatchObject({ run_id: 'run-teammate', status: 'error', error: 'Out of memory' });
    expect(toastsOf('run-teammate')).toEqual([]);
    expect(getNotificationsSnapshot()).toEqual([]);
    expect(store.get(consoleOpenAtom)).toBe(false);
    stop();
  });
});

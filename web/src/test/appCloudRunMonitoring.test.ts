import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CloudRunPollingError, retryAfterMs } from '../api/website';
import type { RunSnapshot, RunSummary } from '@bionodulo/contract';
import type { CloudInviteSession } from '../auth/inviteSession';
import { useCloudCredits } from '../features/cloudRuns/useCloudCredits';
import {
  RECONCILE_DELAYS_MS,
  useCloudRunMonitor,
  type CloudRunMonitorOptions,
} from '../features/cloudRuns/useCloudRunMonitor';
import { runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { createCloudRunPoller, RATE_LIMITED_WAIT_MS } from '../features/runs/pollCloudRun';
import { isOwnRunId, ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import i18n from '../i18n';
import { authUserAtom, cloudAccountAtom, cloudAskAgainAtom, type CloudConfig } from '../state/appAtoms';
import { cloudNodeOutputsAtom } from '../state/cloudPreview';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { canvasRunAtom, canvasRunScopeAtom, getRuns, setRuns, updateRun } from '../state/runs';
import { openedFromOutside } from '../features/workflow/openWorkflow';
import type { RunRecord, Workflow } from '../types';
import { CLOUD_RUN_POLL_VISIBLE_MS } from '../utils/pollingPolicy';

const mocks = vi.hoisted(() => ({
  listCloudRunSummaries: vi.fn(),
  getCloudWorkflow: vi.fn(),
  cloudWorkflowRevision: vi.fn(),
  getCloudRunForPolling: vi.fn(),
  getRunEventPage: vi.fn(),
  call: vi.fn(),
  getCloudCredits: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  listCloudRunSummaries: mocks.listCloudRunSummaries,
  getCloudWorkflow: mocks.getCloudWorkflow,
  cloudWorkflowRevision: mocks.cloudWorkflowRevision,
  getCloudRunForPolling: mocks.getCloudRunForPolling,
  getRunEventPage: mocks.getRunEventPage,
  call: mocks.call,
  getCloudCredits: mocks.getCloudCredits,
}));

const store = getDefaultStore();
const t = i18n.getFixedT('en');
const now = Date.parse('2026-11-20T10:00:00Z');

const workflow: Workflow = {
  id: 'wf-cloud', version: '2.0', app: 'bionodulo', name: 'Cloud QC', description: '', edges: [], outputs: {},
  nodes: [{ id: 'reads', type: 'input_file', position: [0, 0], params: {} }],
};

const hostedConfig: CloudConfig = {
  editorMode: true, user: { id: 'user-a', name: 'Ada', email: 'ada@example.org' },
  team: { id: 'team-a', name: 'Lab' }, accountUrl: null, clerkPublishableKey: null, oauth: null,
};
const desktopConfig: CloudConfig = { ...hostedConfig, editorMode: false, user: null, team: null, accountUrl: 'https://cloud.example' };

function summary(id: string, patch: Partial<RunSummary> = {}): RunSummary {
  return {
    id, workflowId: 'wf-cloud', workflowName: 'Cloud QC', status: 'running', createdAt: new Date(now).toISOString(),
    startedAt: null, completedAt: null, durationMs: null, creditsUsed: null, mine: false, ...patch,
  };
}

function snapshot(id: string, patch: Partial<RunSnapshot> = {}): RunSnapshot {
  return {
    id, workflowId: 'wf-cloud', status: 'running', logs: '', workflowContext: null,
    createdAt: new Date(now).toISOString(), errorMessage: null, completedAt: null,
    durationMs: null, creditsUsed: null, outputLocation: null, ...patch,
  };
}

function monitor(options: Partial<CloudRunMonitorOptions> = {}) {
  const initialProps: CloudRunMonitorOptions = {
    editorMode: true, cloudConfig: hostedConfig, cloudInviteSession: null,
    cloudLogsKey: 'logs:user-a:team-a', activeWorkflow: workflow, t, ...options,
  };
  return renderHook((props: CloudRunMonitorOptions) => useCloudRunMonitor(props), { initialProps });
}

const polled = () => mocks.getCloudRunForPolling.mock.calls.map(([runId]) => runId);
const logLines = () => { flushLogs(); return store.get(logsAtom); };

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(now);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  mocks.listCloudRunSummaries.mockReset().mockResolvedValue([]);
  mocks.getCloudWorkflow.mockReset().mockImplementation(async (id: string) => ({ ...workflow, id }));
  mocks.cloudWorkflowRevision.mockReset().mockReturnValue(new Date(now - 60_000).toISOString());
  mocks.getCloudRunForPolling.mockReset().mockImplementation(async (runId: string) => snapshot(runId));
  // The event log of a worker older than step events: the run is followed by its log text.
  mocks.getRunEventPage.mockReset().mockResolvedValue({ events: [] });
  mocks.call.mockReset().mockResolvedValue({ outputs: [] });
  mocks.getCloudCredits.mockReset().mockResolvedValue(null);
});

afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(cloudAccountAtom, null);
  vi.clearAllTimers();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('restoring the team\'s cloud runs', () => {
  it('lists them after a reload and follows only the unfinished ones, without making a teammate\'s run this person\'s', async () => {
    mocks.listCloudRunSummaries.mockResolvedValue([
      summary('newest', { status: 'running' }),
      summary('older', { status: 'completed', completedAt: new Date(now).toISOString(), workflowId: 'wf-other' }),
    ]);
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });

    expect(getRuns().map(run => [run.run_id, run.status])).toEqual([['newest', 'running'], ['older', 'completed']]);
    expect(polled()).toEqual(['newest']);
    expect(isOwnRunId('newest')).toBe(false);
    view.unmount();
  });

  it('makes an unfinished run this person submitted theirs again, with its progress and one end message', async () => {
    mocks.listCloudRunSummaries.mockResolvedValue([
      summary('mine-going', { mine: true, startedAt: new Date(now - 5 * 60_000).toISOString() }),
      summary('mine-ended', { mine: true, status: 'completed', completedAt: new Date(now - 60_000).toISOString() }),
      summary('theirs', { status: 'running' }),
    ]);
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });

    expect(isOwnRunId('mine-going')).toBe(true);
    expect(isOwnRunId('theirs')).toBe(false);
    // A run that ended while the page was closed is history: read once for its
    // outputs (the open workflow's newest finished run), with no message.
    expect(isOwnRunId('mine-ended')).toBe(false);
    expect(polled().sort()).toEqual(['mine-ended', 'mine-going', 'theirs']);
    await act(async () => { await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS); });
    const progress = getNotificationsSnapshot().filter(item => item.id === runToastId('mine-going'));
    expect(progress).toHaveLength(1);
    expect(progress[0].title).toMatch(/^Running Cloud QC/);

    mocks.getCloudRunForPolling.mockImplementation(async (runId: string) => snapshot(runId, { status: 'completed' }));
    await act(async () => { await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS); });
    const ends = getNotificationsSnapshot().filter(item => item.id === runToastId('mine-going'));
    expect(ends).toHaveLength(1);
    // Timed from when the run started, not from the reload.
    expect(ends[0]).toMatchObject({ tone: 'success', title: expect.stringMatching(/^Finished in 5 min/) });
    expect(getNotificationsSnapshot().filter(item => item.id === runToastId('theirs'))).toEqual([]);
    expect(getNotificationsSnapshot().filter(item => item.id === runToastId('mine-ended'))).toEqual([]);
    view.unmount();
  });

  it('is not done for a guest on a share link', async () => {
    const guest = { workflowId: 'wf-cloud', member: false, role: 'editor' } as CloudInviteSession;
    const view = monitor({ cloudInviteSession: guest });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(mocks.listCloudRunSummaries).not.toHaveBeenCalled();
    view.unmount();
  });

  it('drops the runs it follows when the account or team changes, ending their messages quietly', async () => {
    const view = monitor();
    act(() => {
      rememberOwnRun('mine');
      runFeedback.onSubmitted('mine', 'Cloud QC');
      setRuns([{ run_id: 'mine', status: 'pending', workflow_name: 'Cloud QC', node_statuses: [], node_outputs: {},
        execution_plan: [], previews: {}, artifacts: {}, options: { cloud: true } }]);
      view.result.current.poll('mine');
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(polled()).toEqual(['mine']);

    view.rerender({
      editorMode: true, cloudConfig: { ...hostedConfig, team: { id: 'team-b', name: 'Other lab' } }, cloudInviteSession: null,
      cloudLogsKey: 'logs:user-a:team-b', activeWorkflow: workflow, t,
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS * 2); });

    expect(polled()).toEqual(['mine']);
    expect(runFeedback.phaseOf('mine')).toBe('cancelled');
    expect(getRuns().some(run => run.run_id === 'mine')).toBe(false);
    view.unmount();
  });
});

describe('a run started elsewhere', () => {
  /** What followSaved.ts does when the team has a newer run, and when the person comes back. */
  const look = async (view: ReturnType<typeof monitor>) => {
    let told = false;
    await act(async () => { told = await view.result.current.takeStartedElsewhere(); await vi.advanceTimersByTimeAsync(0); });
    return told;
  };
  const tabOf = (saved: Workflow) => openedFromOutside(saved).workflow;
  const painted = (view: ReturnType<typeof monitor>) => {
    store.set(canvasRunScopeAtom, { workflow: tabOf(workflow), editorMode: true, cloudSources: view.result.current.canvasSources });
    return store.get(canvasRunAtom)?.run_id;
  };

  it('is taken in when it is looked for, and shown on the steps of its unchanged workflow', async () => {
    mocks.listCloudRunSummaries.mockResolvedValue([summary('earlier', { status: 'completed' })]);
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(painted(view)).toBeUndefined();

    mocks.listCloudRunSummaries.mockResolvedValue([summary('from-chat', { mine: true }), summary('earlier', { status: 'completed' })]);
    expect(await look(view)).toBe(true);

    expect(getRuns().map(run => run.run_id)).toEqual(['from-chat', 'earlier']);
    expect(polled()).toContain('from-chat');
    expect(isOwnRunId('from-chat')).toBe(true);
    expect(painted(view)).toBe('from-chat');
    view.unmount();
  });

  it('is painted on a workflow that was made here, though the website hands its fields back in another order', async () => {
    const made: Workflow = { ...workflow, nodes: [{ id: 'reads', type: 'input_file', position: [0, 0], params: { source: 'auto', file: 'reads.fq' } }] };
    mocks.getCloudWorkflow.mockResolvedValue({ ...made, nodes: [{ params: { file: 'reads.fq', source: 'auto' }, type: 'input_file', id: 'reads', position: [0, 0] }] });
    const view = monitor({ activeWorkflow: made });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    act(() => view.result.current.follow([summary('from-chat', { mine: true })]));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    store.set(canvasRunScopeAtom, { workflow: tabOf(made), editorMode: true, cloudSources: view.result.current.canvasSources });
    expect(store.get(canvasRunAtom)?.run_id).toBe('from-chat');
    view.unmount();
  });

  it('has its graph read only when its workflow is open', async () => {
    mocks.listCloudRunSummaries.mockResolvedValue([summary('elsewhere', { workflowId: 'wf-other' })]);
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(polled()).toEqual(['elsewhere']);
    expect(mocks.getCloudWorkflow).not.toHaveBeenCalled();
    view.rerender({
      editorMode: true, cloudConfig: hostedConfig, cloudInviteSession: null, cloudLogsKey: 'logs:user-a:team-a',
      activeWorkflow: { ...workflow, id: 'wf-other' }, t,
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(mocks.getCloudWorkflow).toHaveBeenCalledExactlyOnceWith('wf-other');
    expect(view.result.current.canvasSources.has('elsewhere')).toBe(true);
    view.unmount();
  });

  it('does not take the canvas from a newer run of the person when it is found late', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    act(() => {
      view.result.current.rememberSource('mine-now', tabOf(workflow));
      setRuns([{ run_id: 'mine-now', workflow_id: 'wf-cloud', status: 'running', workflow_name: 'Cloud QC', node_statuses: [], node_outputs: {},
        execution_plan: [], previews: {}, artifacts: {}, options: { cloud: true }, start_time: new Date(now).toISOString() }]);
    });
    mocks.listCloudRunSummaries.mockResolvedValue([summary('older', { createdAt: new Date(now - 60_000).toISOString() })]);
    await look(view);
    expect(getRuns().map(run => run.run_id)).toEqual(['mine-now', 'older']);
    expect(painted(view)).toBe('mine-now');
    view.unmount();
  });

  it('is not painted on a workflow that was saved after the run began, or that cannot be read', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    mocks.cloudWorkflowRevision.mockReturnValue(new Date(now + 1).toISOString());
    mocks.listCloudRunSummaries.mockResolvedValue([summary('older-graph')]);
    const changed = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(getRuns().map(run => run.run_id)).toEqual(['older-graph']);
    expect(painted(changed)).toBeUndefined();
    changed.unmount();

    setRuns([]);
    mocks.getCloudWorkflow.mockRejectedValue(new Error('offline'));
    const unread = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(getRuns().map(run => run.run_id)).toEqual(['older-graph']);
    expect(painted(unread)).toBeUndefined();
    unread.unmount();
  });

  it('cannot be told while the answer to a submission is lost, and then is none this window knows', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    act(() => view.result.current.reconcileSubmission('wf-cloud'));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const listed = [summary('maybe-lost', { mine: true }), summary('known')];
    mocks.listCloudRunSummaries.mockResolvedValue(listed);
    await expect(view.result.current.startedElsewhere()).resolves.toBeNull();
    expect(await look(view)).toBe(false);

    view.unmount();
    mocks.listCloudRunSummaries.mockResolvedValue([]);
    const later = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    mocks.listCloudRunSummaries.mockResolvedValue(listed);
    setRuns([{ run_id: 'known', status: 'running', workflow_name: 'Cloud QC', node_statuses: [], node_outputs: {},
      execution_plan: [], previews: {}, artifacts: {}, options: { cloud: true } }]);
    const found = await later.result.current.startedElsewhere();
    expect(found?.map(run => run.id)).toEqual(['maybe-lost']);
    later.unmount();
  });

  it('is read once more when it has ended by the time it is followed', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    act(() => view.result.current.follow([summary('ended', { status: 'failed', mine: true })]));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(polled()).toEqual(['ended']);
    expect(painted(view)).toBe('ended');
    view.unmount();
  });
});

describe('a run this session submitted', () => {
  it('is followed once, by its events, and not after the account it was followed for is gone', async () => {
    mocks.getRunEventPage.mockImplementation(async (_runId: string, afterSeq: number) => ({
      events: afterSeq === 0 ? [{ seq: 4, type: 'node_start', payload: { node_id: 'reads' }, createdAt: new Date(now).toISOString() }] : [],
    }));
    const view = monitor();
    act(() => {
      view.result.current.poll('sent', { workflow_id: 'wf-cloud' });
      view.result.current.poll('sent', { workflow_id: 'wf-cloud' });
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS); });
    expect(mocks.getCloudRunForPolling.mock.calls.map(([runId, , logs]) => [runId, logs])).toEqual([['sent', 'none'], ['sent', 'none']]);
    expect(mocks.getRunEventPage.mock.calls.map(([, afterSeq]) => afterSeq)).toEqual([0, 4, 4]);
    expect(getRuns()[0].node_statuses).toEqual([{ node_id: 'reads', status: 'running', started_at: new Date(now).toISOString() }]);

    act(() => { view.result.current.poll('late'); });
    view.unmount();
    await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS);
    expect(polled()).toEqual(['sent', 'sent']);
  });

  it('keeps the "submitted" line when polling starts', async () => {
    const view = monitor({ editorMode: false, cloudConfig: desktopConfig, cloudLogsKey: null });
    setLogs([
      { run_id: 'sent', node_id: 'engine', level: 'info', message: 'Run submitted to the cloud', timestamp: '' },
      { run_id: 'sent', node_id: 'cloud', level: 'info', message: 'old worker line', timestamp: '' },
    ]);
    // The website has not answered yet: only what starting to follow the run does is looked at.
    mocks.getCloudRunForPolling.mockReturnValue(new Promise(() => {}));
    act(() => { view.result.current.rememberSource('sent', workflow); });
    act(() => { view.result.current.poll('sent', { workflow_id: 'wf-cloud' }); });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });

    expect(logLines().map(line => line.message)).toEqual(['Run submitted to the cloud']);
    expect(polled()).toEqual(['sent']);
    expect(view.result.current.canvasSources.has('sent')).toBe(true);
    view.unmount();
  });
});

describe('a cloud submission whose answer was lost', () => {
  it('takes the one new run of that workflow as this person\'s in the hosted editor, and tells its end', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    // A run the editor already knew when it gave up waiting cannot be the lost one.
    setRuns([{ run_id: 'known', status: 'completed', workflow_name: 'Cloud QC', node_statuses: [], node_outputs: {},
      execution_plan: [], previews: {}, artifacts: {}, options: { cloud: true } }]);
    mocks.listCloudRunSummaries.mockResolvedValue([
      summary('found', { status: 'failed', mine: true }), summary('known', { status: 'completed', mine: true }),
      summary('teammate', { workflowId: 'wf-other' }),
    ]);
    mocks.getCloudRunForPolling.mockImplementation(async (runId: string) => snapshot(runId, runId === 'found'
      ? { status: 'failed', errorMessage: 'Out of memory' } : {}));

    act(() => view.result.current.reconcileSubmission('wf-cloud'));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });

    expect(isOwnRunId('found')).toBe(true);
    expect(isOwnRunId('teammate')).toBe(false);
    expect(getRuns().map(run => run.run_id).sort()).toEqual(['found', 'known', 'teammate']);
    // Polled although it had already ended, so that its end is told.
    expect(polled()).toContain('found');
    expect(getNotificationsSnapshot().find(item => item.id === runToastId('found'))).toMatchObject({ tone: 'error' });
    view.unmount();
  });

  it('never takes a teammate\'s run of that workflow, even when it is the only new one', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    mocks.listCloudRunSummaries.mockResolvedValue([summary('teammate', { status: 'running' })]);

    act(() => view.result.current.reconcileSubmission('wf-cloud'));
    await act(async () => { await vi.advanceTimersByTimeAsync(RECONCILE_DELAYS_MS[3]); });

    expect(isOwnRunId('teammate')).toBe(false);
    expect(getRuns().map(run => run.run_id)).toEqual(['teammate']);
    view.unmount();
  });

  it('takes nothing from a website that does not say who submitted a run', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const { mine: _mine, ...unsaid } = summary('unsaid', { status: 'failed' });
    mocks.listCloudRunSummaries.mockResolvedValue([unsaid]);

    act(() => view.result.current.reconcileSubmission('wf-cloud'));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });

    expect(isOwnRunId('unsaid')).toBe(false);
    expect(getNotificationsSnapshot()).toEqual([]);
    view.unmount();
  });

  it('takes nothing when two new runs of that workflow could be it', async () => {
    const view = monitor();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    mocks.listCloudRunSummaries.mockResolvedValue([
      summary('one', { status: 'failed', mine: true }), summary('two', { status: 'failed', mine: true }),
    ]);

    act(() => view.result.current.reconcileSubmission('wf-cloud'));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });

    expect(isOwnRunId('one') || isOwnRunId('two')).toBe(false);
    view.unmount();
  });

  it('finds the desktop\'s Run on Cloud by the cloud workflow it submitted, and lists no other run', async () => {
    mocks.listCloudRunSummaries.mockResolvedValue([]);
    const view = monitor({ editorMode: false, cloudConfig: desktopConfig, cloudLogsKey: null });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(mocks.listCloudRunSummaries).not.toHaveBeenCalled();

    act(() => view.result.current.reconcileSubmission('cloud-row', 'local-tab'));
    await act(async () => { await vi.advanceTimersByTimeAsync(RECONCILE_DELAYS_MS[1]); });
    expect(mocks.listCloudRunSummaries).toHaveBeenCalledTimes(2);
    mocks.listCloudRunSummaries.mockResolvedValue([
      summary('desktop-run', { workflowId: 'cloud-row', workflowName: 'Local QC', status: 'queued', mine: true }),
      summary('teammate', { workflowId: 'shared-row' }),
    ]);
    await act(async () => { await vi.advanceTimersByTimeAsync(RECONCILE_DELAYS_MS[2] - RECONCILE_DELAYS_MS[1]); });

    expect(getRuns().map(run => run.run_id)).toEqual(['desktop-run']);
    expect(isOwnRunId('desktop-run')).toBe(true);
    // A run of the tab it was started from, whose Run button shows it, also after polls.
    expect(getRuns()[0].workflow_id).toBe('local-tab');
    // Its messages follow it: the snapshot says it is running.
    expect(runFeedback.phaseOf('desktop-run')).toBe('running');
    expect(polled()).toEqual(['desktop-run']);
    // Found: the last attempt reads nothing more.
    await act(async () => { await vi.advanceTimersByTimeAsync(RECONCILE_DELAYS_MS[3]); });
    expect(mocks.listCloudRunSummaries).toHaveBeenCalledTimes(3);
    view.unmount();
  });

  it('does not look on the desktop when the answer was a refusal', async () => {
    const view = monitor({ editorMode: false, cloudConfig: desktopConfig, cloudLogsKey: null });
    act(() => view.result.current.reconcileSubmission());
    await act(async () => { await vi.advanceTimersByTimeAsync(RECONCILE_DELAYS_MS[3]); });
    expect(mocks.listCloudRunSummaries).not.toHaveBeenCalled();
    view.unmount();
  });
});

describe('a desktop Run on Cloud run', () => {
  it('stands on the steps for the account that sent it only, also after another one was signed in', () => {
    const signIn = (id: string | null) => act(() => store.set(authUserAtom, id ? { id, name: id, color: '', kind: 'account' } : null));
    const finished = (id: string, time: number): RunRecord => ({
      run_id: id, workflow_id: 'wf-cloud', status: 'completed', workflow_name: 'Cloud QC', execution_plan: ['reads'], node_statuses: [],
      node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true }, start_time: new Date(time).toISOString(),
      cloud_outputs: [{ key: `team/${id}/reads/patients.tsv`, name: 'patients.tsv', size: 40, sha256: '', contentType: '', url: '' }],
    });
    const shown = () => store.get(cloudNodeOutputsAtom).reads?.runId;
    signIn('ada');
    const view = monitor({ editorMode: false, cloudConfig: desktopConfig, cloudLogsKey: null });
    act(() => setRuns([finished('of-ada', now)]));
    expect(shown()).toBe('of-ada');
    signIn(null);
    expect(shown()).toBeUndefined();
    signIn('ben');
    expect(shown()).toBeUndefined();
    // The list keeps the other person's run, which is newer, and it does not hide this one.
    act(() => setRuns(runs => [...runs, finished('of-ben', now - 60_000)]));
    expect(shown()).toBe('of-ben');
    signIn('ada');
    expect(shown()).toBe('of-ada');
    view.unmount();
    signIn(null);
  });

  it('stays a run of the tab it was started from when the snapshot names its cloud row', async () => {
    const view = monitor({ editorMode: false, cloudConfig: desktopConfig, cloudLogsKey: null });
    rememberOwnRun('desktop-run');
    setRuns([{ run_id: 'desktop-run', workflow_id: 'local-tab', status: 'pending', workflow_name: 'Local QC', node_statuses: [],
      node_outputs: {}, execution_plan: [], previews: {}, artifacts: {}, options: { cloud: true } }]);
    mocks.getCloudRunForPolling.mockImplementation(async (runId: string) => snapshot(runId, { workflowId: 'cloud-row' }));

    act(() => view.result.current.poll('desktop-run', { workflow_id: 'local-tab', workflow_name: 'Local QC' }));
    await act(async () => { await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS * 2); });

    expect(getRuns()[0]).toMatchObject({ status: 'running', workflow_id: 'local-tab' });
    view.unmount();
  });
});

describe('the website\'s rate limit', () => {
  function poller() {
    const pollers = { current: new Map<string, () => void>() };
    const addLog = vi.fn();
    const poll = createCloudRunPoller({
      cloudRunPollers: pollers, cloudRunPollGeneration: { current: 0 }, setLogs: vi.fn(), updateRun, addLog, t, teamId: 'team-a',
    });
    return { poll, addLog, stop: () => { for (const cancel of pollers.current.values()) cancel(); } };
  }

  it('waits out Retry-After instead of counting a 429 as a failed check', async () => {
    const p = poller();
    mocks.getCloudRunForPolling.mockRejectedValue(new CloudRunPollingError('http', 429, 45_000));
    p.poll('limited');
    await vi.advanceTimersByTimeAsync(0);
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledOnce();

    // Polls on schedule do not ask again before the wait is over.
    await vi.advanceTimersByTimeAsync(40_000);
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(200_000);
    // Many 429s in a row never claim that updates are unavailable.
    expect(p.addLog).not.toHaveBeenCalled();
    expect(getRuns().find(run => run.run_id === 'limited')?.cloud_monitoring_warning).toBeUndefined();
    p.stop();
  });

  it('waits a minute when the 429 does not say how long', async () => {
    const p = poller();
    mocks.getCloudRunForPolling.mockRejectedValueOnce(new CloudRunPollingError('http', 429))
      .mockImplementation(async (runId: string) => snapshot(runId));
    p.poll('limited');
    await vi.advanceTimersByTimeAsync(RATE_LIMITED_WAIT_MS - CLOUD_RUN_POLL_VISIBLE_MS);
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS);
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledTimes(2);
    p.stop();
  });

  it('waits out a 503 that says how long, and goes on when the website answers again', async () => {
    const p = poller();
    mocks.getCloudRunForPolling.mockRejectedValueOnce(new CloudRunPollingError('http', 503, 20_000))
      .mockRejectedValueOnce(new CloudRunPollingError('http', 503, 20_000))
      .mockImplementation(async (runId: string) => snapshot(runId));
    p.poll('busy');
    await vi.advanceTimersByTimeAsync(20_000 - CLOUD_RUN_POLL_VISIBLE_MS);
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(mocks.getCloudRunForPolling.mock.calls.length).toBeGreaterThan(3);
    expect(getRuns().find(run => run.run_id === 'busy')?.cloud_monitoring_warning).toBeUndefined();
    expect(p.addLog).not.toHaveBeenCalledWith(expect.objectContaining({ level: 'warn' }));
    p.stop();
  });

  it('says that updates are unavailable when the 503s go on, however long each asks to wait', async () => {
    const p = poller();
    mocks.getCloudRunForPolling.mockRejectedValue(new CloudRunPollingError('http', 503, 3_600_000));
    p.poll('down');
    // No wait is longer than a minute. Three are waited out, then each is a failed check.
    await vi.advanceTimersByTimeAsync(4 * 60_000);
    expect(p.addLog).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2 * 60_000);
    expect(p.addLog).toHaveBeenCalledWith(expect.objectContaining({ level: 'warn', message: t('console.actions.cloudStatusUnavailable') }));
    p.stop();
  });

  it('counts other failed checks, a 503 without a wait among them', async () => {
    const p = poller();
    mocks.getCloudRunForPolling.mockRejectedValue(new CloudRunPollingError('http', 503));
    p.poll('down');
    await vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS * 3);
    expect(p.addLog).toHaveBeenCalledWith(expect.objectContaining({ level: 'warn', message: t('console.actions.cloudStatusUnavailable') }));
    p.stop();
  });

  it('reads Retry-After in seconds or as a date', () => {
    expect(retryAfterMs('30', now)).toBe(30_000);
    expect(retryAfterMs(new Date(now + 90_000).toUTCString(), now)).toBe(90_000);
    expect(retryAfterMs('soon', now)).toBeUndefined();
    expect(retryAfterMs(null, now)).toBeUndefined();
  });
});

describe('cloud credits', () => {
  it('shows the team\'s plan and credits while there is a cloud account, and forgets them after', async () => {
    mocks.getCloudCredits.mockResolvedValue({ remaining: 40, monthlyCredits: 100, usedCredits: 60, plan: 'team' });
    const view = renderHook(({ eligible, teamId }) => useCloudCredits({ eligible, teamId }), {
      initialProps: { eligible: true, teamId: 'team-a' as string | null },
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(store.get(cloudAccountAtom)).toEqual({ plan: 'team', credits: { remaining: 40, total: 100 } });

    view.rerender({ eligible: false, teamId: null });
    expect(store.get(cloudAccountAtom)).toBeNull();
    view.unmount();
  });

  it('keeps who answers the assistant, and asks again at once when told to', async () => {
    const assistant = { private: true, models: [] };
    mocks.getCloudCredits.mockResolvedValue({ remaining: 40, monthlyCredits: 100, usedCredits: 60, plan: 'team', assistant });
    const view = renderHook(() => useCloudCredits({ eligible: true, teamId: 'team-a' }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(store.get(cloudAccountAtom)?.assistant).toEqual(assistant);

    mocks.getCloudCredits.mockResolvedValue({ remaining: 40, monthlyCredits: 100, usedCredits: 60, plan: 'free', assistant: { private: false, models: [] } });
    await act(async () => { store.set(cloudAskAgainAtom, times => times + 1); await vi.advanceTimersByTimeAsync(0); });
    expect(store.get(cloudAccountAtom)?.assistant?.private).toBe(false);
    view.unmount();
  });

  it('asks nothing without a cloud account', async () => {
    const view = renderHook(() => useCloudCredits({ eligible: false, teamId: null }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(mocks.getCloudCredits).not.toHaveBeenCalled();
    view.unmount();
  });
});

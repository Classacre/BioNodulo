// A cloud run whose answer was lost, and Stop. The person stopped the workflow,
// so the run is cancelled when it turns up among the team's runs; a run that is
// not certainly that one is never touched. The real monitor, the real run path
// and the real Stop, with the website's answers played by the test.

import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunSummary } from '@bionodulo/contract';
import { CloudRunSubmissionError, WebsiteApiError } from '../api/website';
import { stopActiveRun } from '../commands/definitions/runControl';
import { useCloudRunMonitor, type CloudRunMonitorOptions } from '../features/cloudRuns/useCloudRunMonitor';
import { runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { isOwnRunId, ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import { activeRunAtom } from '../features/runs/runProgress';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import i18n, { setLanguage } from '../i18n';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { canvasRunScopeAtom, getRuns, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ list: vi.fn(), snapshot: vi.fn(), events: vi.fn(), cancel: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  listCloudRunSummaries: mocks.list, getCloudRunForPolling: mocks.snapshot,
  getRunEventPage: mocks.events, cancelCloudRun: mocks.cancel, call: vi.fn().mockResolvedValue({ outputs: [] }),
}));
// Stop asks when a run has been going for over a minute.
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(), confirmDialog: async () => true,
}));

const store = getDefaultStore();
const realTimeout = globalThis.setTimeout;
const STARTED = Date.parse('2026-12-20T10:00:00Z');
const MAY_START = 'One stopped run of "QC" may still start';
const CANCELLED_LATE = 'A run you stopped turned up and was cancelled';

function workflowOf(id: string, name = 'QC'): Workflow {
  return {
    id, version: '2.0', app: 'bionodulo', name, description: '', edges: [], outputs: {},
    nodes: [{ id: 'a', type: 'fastqc', position: [0, 0], params: {} }],
  };
}
const workflow = workflowOf('wf');

function summary(id: string, patch: Partial<RunSummary> = {}): RunSummary {
  return {
    id, workflowId: 'wf', workflowName: 'QC', status: 'running', createdAt: new Date().toISOString(),
    startedAt: null, completedAt: null, durationMs: null, creditsUsed: null, mine: true, ...patch,
  };
}

/** Advances the clock, and lets the code that loads on first use arrive, which takes real time. */
const tick = (ms = 0) => act(async () => {
  await vi.advanceTimersByTimeAsync(ms);
  for (let turn = 0; turn < 5; turn += 1) {
    await new Promise(resolve => { setImmediate(resolve); });
    await vi.advanceTimersByTimeAsync(0);
  }
});
/** Waits, without the clock moving, for something that hangs on code loaded on first use. */
async function arrives(done: () => boolean): Promise<void> {
  for (let turn = 0; turn < 400 && !done(); turn += 1) {
    await new Promise(resolve => { realTimeout(resolve, 5); });
    await tick();
  }
  expect(done()).toBe(true);
}
const titles = () => getNotificationsSnapshot().map(item => item.title);
const shown = (title: string) => arrives(() => titles().includes(title));
const cancelled = () => mocks.cancel.mock.calls.map(([runId]) => runId);
const statusOf = (runId: string) => getRuns().find(run => run.run_id === runId)?.status;
const canStop = () => store.get(activeRunAtom) !== null;

interface Sent { ok: (runId: string) => void; lose: () => void; refuse: (reason: string) => void; settled: boolean }
/** Every request sent in the open case: one left without an answer would keep the next case from sending. */
let sent: Sent[] = [];
let unmount = () => {};

/** The editor of one account; `row` is the cloud workflow a tab is submitted as. */
async function editor({ editorMode = true, row = (id: string) => id, open = workflow } = {}) {
  store.set(canvasRunScopeAtom, { workflow: open, editorMode, cloudSources: new Map() });
  const props = (team: string): CloudRunMonitorOptions => ({
    editorMode,
    cloudConfig: {
      editorMode, user: editorMode ? { id: 'u', name: 'Ada', email: 'ada@example.org' } : null,
      team: editorMode ? { id: team, name: team } : null, accountUrl: null, clerkPublishableKey: null, oauth: null,
    },
    cloudInviteSession: null, cloudLogsKey: `logs:${team}`, activeWorkflow: open, t: i18n.getFixedT('en'),
  });
  const view = renderHook((options: CloudRunMonitorOptions) => useCloudRunMonitor(options), { initialProps: props('team-a') });
  unmount = view.unmount;
  await tick();
  const host = {
    editorMode, objectInfo: {}, validate: async () => ({ valid: true, errors: [] }), resolve: async () => null,
    submit: (wf: Workflow) => new Promise<RunRecord>((resolve, reject) => {
      const entry: Sent = {
        settled: false,
        ok: runId => { entry.settled = true; resolve({ run_id: runId, status: 'pending', cloud: true, workflow_name: wf.name } as never); },
        lose: () => { entry.settled = true; reject(new CloudRunSubmissionError('network', true, row(wf.id!))); },
        refuse: reason => { entry.settled = true; reject(new CloudRunSubmissionError(reason, false, row(wf.id!), 409)); },
      };
      sent.push(entry);
    }),
    get cloudRuns() { return view.result.current; },
  } as unknown as RunSubmissionHost;
  return {
    /** Presses Run; the request is out when this resolves. */
    press: async (batch = 1, wf = open) => {
      const before = sent.length;
      void submitWorkflowRun({ workflow: wf, mode: 'cloud', batch }, host);
      await arrives(() => sent.length === before + 1);
    },
    stop: async () => { act(() => { void stopActiveRun(); }); await tick(); },
    /** What the editor inside a chat asks every few seconds. */
    startedElsewhere: () => view.result.current.startedElsewhere(),
    changeTeam: async () => { view.rerender(props('team-b')); await tick(); },
  };
}

/** A batch of which the first run was admitted as m1 and the second is on its way when Stop is pressed, and loses its answer. */
async function stopThenLose(options?: Parameters<typeof editor>[0]) {
  const app = await editor(options);
  await app.press(3);
  sent[0].ok('m1');
  await tick();
  expect(sent).toHaveLength(2);
  await app.stop();
  expect(cancelled()).toEqual(['m1']);
  return app;
}

// What the monitor and a found run load on first use, fetched before the clock is the test's.
beforeAll(async () => { await import('../features/runs/pollCloudRun'); });

beforeEach(async () => {
  await setLanguage('en');
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
  vi.setSystemTime(STARTED);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  sent = [];
  mocks.list.mockReset().mockResolvedValue([]);
  mocks.cancel.mockReset().mockResolvedValue({});
  mocks.events.mockReset().mockResolvedValue({ events: [] });
  mocks.snapshot.mockReset().mockImplementation(async (id: string) => ({
    id, workflowId: 'wf', status: 'running', logs: '', workflowContext: null, createdAt: null, errorMessage: null,
    completedAt: null, durationMs: null, creditsUsed: null, outputLocation: null,
  }));
});

afterEach(async () => {
  unmount();
  // An answer can send the batch's next run, so the list grows while it is settled.
  for (let index = 0; index < sent.length; index += 1) {
    if (!sent[index].settled) sent[index].refuse('end of the case');
    await tick();
  }
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(ownRunIdsAtom, new Set<string>());
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('a cloud run whose answer was lost, after Stop', () => {
  it('is cancelled once when it turns up, and a message says so', async () => {
    await stopThenLose();
    mocks.list.mockResolvedValue([summary('late'), summary('m1', { status: 'cancelled' })]);
    sent[1].lose();
    await tick();
    await shown(CANCELLED_LATE);

    expect(cancelled()).toEqual(['m1', 'late']);
    expect(statusOf('late')).toBe('cancelled');
    expect(canStop()).toBe(false);
    expect(titles()).not.toContain('Run queued');
    // The later readings find nothing more to do, and the third run of the batch was never sent.
    await tick(130_000);
    expect(cancelled()).toEqual(['m1', 'late']);
    expect(sent).toHaveLength(2);
  });

  it('is announced while it has not turned up, and the console still says that the answer was lost', async () => {
    await stopThenLose();
    sent[1].lose();
    await tick();
    await shown(MAY_START);

    const warning = getNotificationsSnapshot().find(item => item.title === MAY_START);
    expect(warning).toMatchObject({ tone: 'warning', duration: 0, message: expect.stringContaining('the editor cancels it') });
    expect(titles()).not.toContain('Run queued');
    flushLogs();
    expect(store.get(logsAtom).at(-1)).toMatchObject({ level: 'warn', message: expect.stringContaining('Run submission outcome unknown') });

    // The second message takes the place of the first.
    mocks.list.mockResolvedValue([summary('late')]);
    await tick(15_000);
    await shown(CANCELLED_LATE);
    expect(titles()).not.toContain(MAY_START);
  });

  it('is cancelled as well when the answer was lost first and Stop came before it turned up', async () => {
    const app = await editor();
    await app.press(3);
    sent[0].ok('m1');
    await tick();
    sent[1].lose();
    await tick(5_000);
    await app.stop();
    expect(cancelled()).toEqual(['m1']);

    mocks.list.mockResolvedValue([summary('late', { createdAt: new Date(STARTED).toISOString() })]);
    await tick(10_000);

    expect(cancelled()).toEqual(['m1', 'late']);
    expect(canStop()).toBe(false);
    await shown(CANCELLED_LATE);
  });

  it('is claimed and followed as before when nobody pressed Stop', async () => {
    const app = await editor();
    await app.press();
    mocks.list.mockResolvedValue([summary('late')]);
    sent[0].lose();
    await tick();

    expect(cancelled()).toEqual([]);
    expect(isOwnRunId('late')).toBe(true);
    expect(canStop()).toBe(true);
    expect(mocks.snapshot.mock.calls.map(([runId]) => runId)).toContain('late');
    expect(titles()).toContain('Run submission outcome unknown');
    expect(titles()).not.toContain(MAY_START);
  });

  const before = new Date(STARTED - 2 * 60_000 - 1_000).toISOString();
  it.each<[string, () => RunSummary[]]>([
    ['a teammate\'s run', () => [summary('other', { mine: false })]],
    ['a run the website does not say who submitted', () => {
      const { mine: _mine, ...unsaid } = summary('other');
      return [unsaid as RunSummary];
    }],
    ['one of two runs it could be', () => [summary('one'), summary('two')]],
    ['a run created before the request was sent', () => [summary('older', { createdAt: before })]],
    ['a run of another workflow', () => [summary('other', { workflowId: 'wf-2' })]],
  ])('never cancels %s', async (_case, runs) => {
    await stopThenLose();
    mocks.list.mockResolvedValue(runs());
    sent[1].lose();
    await tick();
    await tick(130_000);
    expect(cancelled()).toEqual(['m1']);
    // Listed as after a reload, where Cancel reaches it.
    for (const run of runs()) expect(statusOf(run.id)).toBe('running');
  });

  it('is told apart from the run of a newer press that has no answer yet', async () => {
    const app = await stopThenLose();
    sent[1].lose();
    await tick();
    await app.press();
    mocks.list.mockResolvedValue([summary('new')]);
    await tick(15_000);
    expect(cancelled()).toEqual(['m1']);
    sent[2].ok('new');
    await tick();
    expect(cancelled()).toEqual(['m1']);

    mocks.list.mockResolvedValue([summary('new'), summary('late', { createdAt: new Date(STARTED).toISOString() })]);
    await tick(45_000);
    expect(cancelled()).toEqual(['m1', 'late']);
    expect(statusOf('new')).toBe('running');
    expect(canStop()).toBe(true);
  });

  it.each([
    [403, 'You do not have permission to cancel this run.'],
    [502, 'The worker is being stopped. Press Cancel again in a few minutes to close the run.'],
  ])('is this person\'s and goes on when the website refuses to cancel it (%i)', async (status, reason) => {
    const app = await stopThenLose();
    mocks.cancel.mockRejectedValue(new WebsiteApiError(reason, status));
    mocks.list.mockResolvedValue([summary('late')]);
    sent[1].lose();
    await tick();
    expect(getNotificationsSnapshot()).toContainEqual(expect.objectContaining({ tone: 'error', message: reason }));
    await tick(130_000);

    // The editor does not ask again by itself.
    expect(cancelled()).toEqual(['m1', 'late']);
    expect(isOwnRunId('late')).toBe(true);
    expect(statusOf('late')).toBe('running');
    expect(mocks.snapshot.mock.calls.map(([runId]) => runId)).toContain('late');
    // The run is found: nothing may "still start".
    expect(titles()).not.toContain(MAY_START);

    mocks.cancel.mockResolvedValue({});
    await app.stop();
    expect(cancelled()).toEqual(['m1', 'late', 'late']);
    expect(statusOf('late')).toBe('cancelled');
  });

  it('is not cancelled when it has already ended: its end is told', async () => {
    await stopThenLose();
    mocks.snapshot.mockImplementation(async (id: string) => ({
      id, workflowId: 'wf', status: 'completed', logs: '', workflowContext: null, createdAt: null, errorMessage: null,
      completedAt: null, durationMs: null, creditsUsed: null, outputLocation: null,
    }));
    mocks.list.mockResolvedValue([summary('late', { status: 'completed' })]);
    sent[1].lose();
    await tick();
    await tick(10);

    expect(cancelled()).toEqual(['m1']);
    expect(getNotificationsSnapshot().find(item => item.id === runToastId('late'))).toMatchObject({ tone: 'success' });
    expect(titles()).not.toContain(MAY_START);
  });

  it('is cancelled also when the code with the words cannot be loaded, with the usual messages', async () => {
    vi.doMock('../features/cloudRuns/lostRunNotices', () => { throw new Error('gone'); });
    try {
      await stopThenLose();
      sent[1].lose();
      await tick();
      await shown('Run submission outcome unknown');
      mocks.list.mockResolvedValue([summary('late')]);
      await tick(15_000);
      await shown('Run cancelled');

      expect(cancelled()).toEqual(['m1', 'late']);
      expect(statusOf('late')).toBe('cancelled');
    } finally {
      vi.doUnmock('../features/cloudRuns/lostRunNotices');
    }
  });

  it.each([
    ['the same workflow', workflow],
    ['another workflow', workflowOf('wf-2', 'Other')],
  ])('is still looked for after a newer press of %s was refused', async (_case, newer) => {
    const app = await stopThenLose();
    sent[1].lose();
    await tick(5_000);
    await app.press(1, newer);
    sent[2].refuse('Concurrent job limit reached');
    await tick();
    expect(cancelled()).toEqual(['m1']);

    mocks.list.mockResolvedValue([summary('late', { createdAt: new Date(STARTED).toISOString() })]);
    await tick(15_000);
    expect(cancelled()).toEqual(['m1', 'late']);
    await shown(CANCELLED_LATE);
  });

  it('is not taken for a run that another window of this browser submitted', async () => {
    await stopThenLose();
    sent[1].lose();
    await tick(5_000);
    rememberOwnRun('other-window');
    mocks.list.mockResolvedValue([summary('other-window')]);
    await tick(130_000);
    expect(cancelled()).toEqual(['m1']);
    expect(statusOf('other-window')).toBe('running');
  });

  it('is cancelled when two presses lost their answers and one Stop came after both', async () => {
    const app = await editor();
    await app.press(2);
    sent[0].ok('m1');
    await tick();
    sent[1].lose();
    await tick(1_000);
    await app.press();
    sent[2].lose();
    await tick(1_000);
    await app.stop();

    mocks.list.mockResolvedValue([summary('late', { createdAt: new Date(STARTED).toISOString() })]);
    await tick(15_000);
    expect(cancelled()).toEqual(['m1', 'late']);
    // The other one is still looked for.
    mocks.list.mockResolvedValue([
      summary('late', { status: 'cancelled' }), summary('later', { createdAt: new Date(STARTED).toISOString() }),
    ]);
    await tick(45_000);
    expect(cancelled()).toEqual(['m1', 'late', 'later']);
  });

  it('is claimed when it could also be the run of a lost press nobody stopped, and nothing is cancelled on a guess after that', async () => {
    const app = await stopThenLose();
    sent[1].lose();
    await tick(1_000);
    await app.press();
    mocks.list.mockResolvedValue([summary('either', { createdAt: new Date(STARTED).toISOString() })]);
    sent[2].lose();
    await tick();
    expect(cancelled()).toEqual(['m1']);
    expect(isOwnRunId('either')).toBe(true);
    expect(canStop()).toBe(true);

    mocks.list.mockResolvedValue([summary('either'), summary('second', { createdAt: new Date(STARTED).toISOString() })]);
    await tick(130_000);
    expect(cancelled()).toEqual(['m1']);
  });

  it('does not come back while its cancel is out', async () => {
    let answer = () => {};
    await stopThenLose();
    mocks.cancel.mockImplementation(() => new Promise<void>(resolve => { answer = resolve; }));
    mocks.list.mockResolvedValue([summary('late')]);
    sent[1].lose();
    await tick();
    expect(cancelled()).toEqual(['m1', 'late']);
    // The next reading still sees it running.
    await tick(15_000);
    expect(canStop()).toBe(false);
    expect(cancelled()).toEqual(['m1', 'late']);
    answer();
    await tick();
    expect(statusOf('late')).toBe('cancelled');
    await shown(CANCELLED_LATE);
    expect(titles()).not.toContain('Run cancelled');
  });

  it('is not put into the list of another team when the team changes while its cancel is out', async () => {
    let answer = () => {};
    const app = await stopThenLose();
    mocks.cancel.mockImplementation(() => new Promise<void>(resolve => { answer = resolve; }));
    mocks.list.mockResolvedValue([summary('late')]);
    sent[1].lose();
    await tick();
    expect(cancelled()).toEqual(['m1', 'late']);
    mocks.list.mockResolvedValue([]);
    await app.changeTeam();
    answer();
    await tick(130_000);
    expect(getRuns()).toEqual([]);
    expect(cancelled()).toEqual(['m1', 'late']);
  });

  it('is found on the desktop by its cloud row, cancelled, and listed under the tab it was started from', async () => {
    const local = workflowOf('local-tab', 'Local QC');
    await stopThenLose({ editorMode: false, row: () => 'cloud-row', open: local });
    mocks.list.mockResolvedValue([summary('late', { workflowId: 'cloud-row' }), summary('teammate', { workflowId: 'cloud-2', mine: false })]);
    sent[1].lose();
    await tick();
    await tick(10);

    expect(cancelled()).toEqual(['m1', 'late']);
    expect(getRuns().map(run => [run.run_id, run.workflow_id, run.status])).toEqual([
      ['late', 'local-tab', 'cancelled'], ['m1', 'local-tab', 'cancelled'],
    ]);
  });
});

describe('the messages about a stopped run', () => {
  const name = '<b>QC</b> & "more"';

  it('name the workflow as it is written, in English and Spanish', async () => {
    const { cancelledLate, lostAfterStop } = await import('../features/cloudRuns/lostRunNotices');
    lostAfterStop(name);
    expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({
      tone: 'warning', title: `One stopped run of "${name}" may still start`,
    })]);
    cancelledLate(name);
    expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({
      tone: 'info', title: CANCELLED_LATE, message: expect.stringContaining(`one run of "${name}"`),
    })]);
    await setLanguage('es');
    lostAfterStop('');
    expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({
      title: `Una ejecución detenida de "${i18n.t('common.untitled')}" aún podría iniciarse`,
    })]);
    await setLanguage('en');
  });

  it('is cancelled also when a reading for runs started elsewhere saw it while its answer was still out', async () => {
    const ed = await editor();
    await ed.press();
    mocks.list.mockResolvedValue([summary('late')]);
    const reading = ed.startedElsewhere();
    await tick();
    await ed.stop();
    sent[0].lose();
    // Not a run started elsewhere: it may be the one that was lost, which its own readings decide.
    await expect(reading).resolves.toBeNull();
    await arrives(() => cancelled().length === 1);
    expect(cancelled()).toEqual(['late']);
  });
});

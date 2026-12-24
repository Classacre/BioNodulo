// Stop while a batch is still being sent: nothing more is sent, and every run
// of it that was admitted, also while the question was open or on its way,
// is cancelled.

import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunOptions } from '../api/runs';
import { CONFIRM_STOP_AFTER_MS, stopActiveRun } from '../commands/definitions/runControl';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { activeRunAtom } from '../features/runs/runProgress';
import { runsLeftToSend, submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { runSubmittingAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, getRuns, setRuns, updateRun } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ apiPost: vi.fn(), cancelCloudRun: vi.fn(), confirmDialog: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: mocks.apiPost,
}));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  cancelCloudRun: mocks.cancelCloudRun,
}));
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(),
  confirmDialog: mocks.confirmDialog,
}));

const store = getDefaultStore();

const workflow: Workflow = {
  id: 'wf-batch', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', edges: [], outputs: {},
  nodes: [{ id: 'qc_00000001', type: 'fastqc', position: [0, 0], params: {} }],
};

/** A host whose submissions answer only when the test lets them, like a slow cloud submit. */
function slowHost(cloud = false) {
  const answers: Array<() => void> = [];
  const refusals: Array<() => void> = [];
  const submit = vi.fn((_wf: Workflow, options: RunOptions) => new Promise<RunRecord>((resolve, reject) => {
    refusals.push(() => reject(new Error('refused')));
    const runId = `m-${answers.length + 1}`;
    answers.push(() => resolve({
      run_id: runId, status: 'pending', workflow_name: options.name, ...(cloud ? { cloud: true } : {}),
    } as RunRecord));
  }));
  const host: RunSubmissionHost = {
    editorMode: cloud,
    objectInfo: {},
    validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async () => ({ execution_ready: true } as never)),
    submit,
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  };
  /** Lets submission `n` (1-based) answer, once the loop has sent it. */
  const answer = async (n: number) => {
    await vi.waitFor(() => expect(answers.length).toBeGreaterThanOrEqual(n));
    answers[n - 1]();
    await vi.waitFor(() => expect(getRuns().some(run => run.run_id === `m-${n}`)).toBe(true));
  };
  return { host, submit, answer, refuse: (n: number) => refusals[n - 1](), sent: () => answers.length };
}

const cancelledLocal = () => mocks.apiPost.mock.calls.map(([path]) => String(path)).filter(path => path.endsWith('/cancel'));
const messages = () => getNotificationsSnapshot().map(item => [item.title, item.message]);
const statusOf = (runId: string) => getRuns().find(run => run.run_id === runId)?.status;

beforeEach(async () => {
  await setLanguage('en');
  mocks.apiPost.mockReset().mockResolvedValue({});
  mocks.cancelCloudRun.mockReset().mockResolvedValue({});
  mocks.confirmDialog.mockReset().mockResolvedValue(true);
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
});

afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(runSubmittingAtom, false);
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
});

describe('Stop during a batch submission', () => {
  it('sends nothing more and cancels every run that was admitted, the one on its way included', async () => {
    const { host, submit, answer, sent } = slowHost();
    const sending = submitWorkflowRun({ workflow, mode: 'local', batch: 10 }, host);
    await answer(1);
    await answer(2);
    await answer(3);
    // Member 3 is admitted and member 4 is on its way: the button is Stop.
    await vi.waitFor(() => expect(sent()).toBe(4));
    expect(store.get(activeRunAtom)?.run_id).toBeDefined();
    expect(store.get(runSubmittingAtom)).toBe(true);
    expect(runsLeftToSend('wf-batch')).toBe(7);

    const stopping = stopActiveRun();
    await vi.waitFor(() => expect(cancelledLocal()).toHaveLength(3));
    expect(cancelledLocal()).toEqual(['/api/queue/m-3/cancel', '/api/queue/m-2/cancel', '/api/queue/m-1/cancel']);
    // The message does not wait for member 4, whose answer can take minutes.
    await vi.waitFor(() => expect(messages()).toEqual([['3 runs cancelled', 'RNA-seq QC']]));
    // The answer for member 4 comes after Stop: it is admitted, and cancelled.
    await answer(4);
    await stopping;
    await sending;

    expect(submit).toHaveBeenCalledTimes(4);
    expect(cancelledLocal()).toEqual([
      '/api/queue/m-3/cancel', '/api/queue/m-2/cancel', '/api/queue/m-1/cancel', '/api/queue/m-4/cancel',
    ]);
    expect(['m-1', 'm-2', 'm-3', 'm-4'].map(statusOf)).toEqual(['cancelled', 'cancelled', 'cancelled', 'cancelled']);
    expect(store.get(activeRunAtom)).toBeNull();
    expect(store.get(runSubmittingAtom)).toBe(false);
    // Still one message for the whole batch, counted up, naming the workflow rather than the first run of it ("RNA-seq QC (3/10)").
    expect(messages()).toEqual([['4 runs cancelled', 'RNA-seq QC']]);
    // Nothing is left to send for a later Stop to find.
    expect(runsLeftToSend('wf-batch')).toBe(0);
  });

  describe('while the run on its way has no answer', () => {
    /** A batch of which two runs were admitted and the third is on its way when Stop is pressed. */
    async function stopped() {
      const h = slowHost();
      const sending = submitWorkflowRun({ workflow, mode: 'local', batch: 5 }, h.host);
      await h.answer(1);
      await h.answer(2);
      await vi.waitFor(() => expect(h.sent()).toBe(3));
      const stopping = stopActiveRun();
      await vi.waitFor(() => expect(messages()).toHaveLength(1));
      return { ...h, done: () => Promise.all([stopping, sending]) };
    }

    it('does not bring back a message the person has closed when that run never came to be', async () => {
      const h = await stopped();
      expect(messages()).toEqual([['2 runs cancelled', 'RNA-seq QC']]);
      dismissAllNotifications();
      h.refuse(3);
      await h.done();
      expect(messages().filter(([title]) => String(title).includes('cancelled'))).toEqual([]);
    });

    it('keeps the count when the late run could not be cancelled, and says why', async () => {
      const h = await stopped();
      mocks.apiPost.mockRejectedValue(new Error('engine offline'));
      await h.answer(3);
      await h.done();
      expect(messages()).toContainEqual(['2 runs cancelled', 'RNA-seq QC']);
      expect(messages()).toContainEqual(['Could not cancel run', 'engine offline']);
      expect(statusOf('m-3')).toBe('pending');
    });

    it('gives a run whose first cancel failed its own message when it ends as cancelled after all', async () => {
      mocks.apiPost.mockImplementation(async (path: string) => {
        if (path === '/api/queue/m-1/cancel') throw new Error('timed out');
        return {};
      });
      const h = slowHost();
      const sending = submitWorkflowRun({ workflow, mode: 'local', batch: 5 }, h.host);
      await h.answer(1);
      await h.answer(2);
      await vi.waitFor(() => expect(h.sent()).toBe(3));
      const stopping = stopActiveRun();
      await vi.waitFor(() => expect(messages()).toContainEqual(['1 run cancelled', 'RNA-seq QC']));
      runFeedback.onRunEvent('queue_cancel', { run_id: 'm-1' });
      expect(messages()).toContainEqual(['Run cancelled', 'RNA-seq QC (1/5)']);
      await h.answer(3);
      await Promise.all([stopping, sending]);
      expect(messages()).toContainEqual(['2 runs cancelled', 'RNA-seq QC']);
    });
  });

  it('stops a hosted batch of cloud runs, so the rest is never sent or billed', async () => {
    store.set(canvasRunScopeAtom, { workflow, editorMode: true, cloudSources: new Map() });
    const { host, submit, answer, sent } = slowHost(true);
    const sending = submitWorkflowRun({ workflow, mode: 'cloud', batch: 5 }, host);
    await answer(1);
    await vi.waitFor(() => expect(sent()).toBe(2));

    const stopping = stopActiveRun();
    await vi.waitFor(() => expect(mocks.cancelCloudRun).toHaveBeenCalledTimes(1));
    await answer(2);
    await stopping;
    await sending;

    expect(submit).toHaveBeenCalledTimes(2);
    expect(mocks.cancelCloudRun.mock.calls.map(([runId]) => runId)).toEqual(['m-1', 'm-2']);
    expect(mocks.apiPost).not.toHaveBeenCalled();
  });

  it('asks with the number of runs it stops, and cancels the runs admitted while the question was open', async () => {
    const { host, submit, answer, sent } = slowHost();
    const sending = submitWorkflowRun({ workflow, mode: 'local', batch: 10 }, host);
    await answer(1);
    await answer(2);
    // The first run has been going for over a minute: Stop asks.
    updateRun('m-1', { status: 'running', start_time: new Date(Date.now() - CONFIRM_STOP_AFTER_MS - 5_000).toISOString() });
    let reply: (value: boolean) => void = () => {};
    mocks.confirmDialog.mockImplementation(() => new Promise<boolean>(resolve => { reply = resolve; }));
    await vi.waitFor(() => expect(sent()).toBe(3));

    const stopping = stopActiveRun();
    await vi.waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalledOnce());
    // Two runs admitted, and eight still to send (the one on its way included).
    expect(mocks.confirmDialog.mock.calls[0][0]).toMatchObject({
      title: 'Cancel runs?', message: 'Cancel all 10 runs of RNA-seq QC?', confirmLabel: 'Cancel runs',
    });
    // The batch goes on while the question is open.
    await answer(3);
    await answer(4);
    await vi.waitFor(() => expect(sent()).toBe(5));
    expect(cancelledLocal()).toEqual([]);

    reply(true);
    await vi.waitFor(() => expect(cancelledLocal()).toHaveLength(4));
    await answer(5);
    await stopping;
    await sending;

    // Nothing was sent after Stop was confirmed; all five admitted runs are cancelled, waiting ones first.
    expect(submit).toHaveBeenCalledTimes(5);
    expect(cancelledLocal()).toEqual([
      '/api/queue/m-4/cancel', '/api/queue/m-3/cancel', '/api/queue/m-2/cancel', '/api/queue/m-1/cancel',
      '/api/queue/m-5/cancel',
    ]);
    expect(getNotificationsSnapshot().map(item => item.title)).toEqual(['5 runs cancelled']);
  });

  it('lets the batch go on, untouched, when the question is declined', async () => {
    const { host, submit, answer } = slowHost();
    const sending = submitWorkflowRun({ workflow, mode: 'local', batch: 4 }, host);
    await answer(1);
    updateRun('m-1', { status: 'running', start_time: new Date(Date.now() - CONFIRM_STOP_AFTER_MS - 5_000).toISOString() });
    mocks.confirmDialog.mockResolvedValue(false);

    await stopActiveRun();
    for (const n of [2, 3, 4]) await answer(n);
    await sending;

    expect(submit).toHaveBeenCalledTimes(4);
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(['m-1', 'm-2', 'm-3', 'm-4'].map(statusOf)).toEqual(['running', 'pending', 'pending', 'pending']);
  });

  it('leaves a batch of another workflow alone', async () => {
    const { host, submit, answer } = slowHost();
    const other: Workflow = { ...workflow, id: 'wf-other', name: 'Other' };
    const sending = submitWorkflowRun({ workflow: other, mode: 'local', batch: 3 }, host);
    await answer(1);
    // The open tab has its own run, which Stop stops.
    setRuns([...getRuns(), {
      run_id: 'open-run', workflow_id: 'wf-batch', workflow_name: 'RNA-seq QC', status: 'running', node_statuses: [],
      node_outputs: {}, execution_plan: [], previews: {}, artifacts: {}, start_time: new Date().toISOString(),
    }]);
    store.set(ownRunIdsAtom, new Set([...store.get(ownRunIdsAtom), 'open-run']));

    await stopActiveRun();
    await answer(2);
    await answer(3);
    await sending;

    expect(cancelledLocal()).toEqual(['/api/queue/open-run/cancel']);
    expect(submit).toHaveBeenCalledTimes(3);
  });
});

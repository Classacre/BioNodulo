import { act, render, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunOptions } from '../../api/runs';
import type { CheckpointRecord } from '../../hooks/workflow/useWorkflowRuntimeArtifacts';
import { queueModeAtom } from '../../hooks/workflow/useQueueMode';
import type { WorkflowValidation } from '../../hooks/workflow/useWorkflowValidation';
import { cloudConfigAtom, type CloudConfig } from '../../state/appAtoms';
import { getDialogSnapshot, resolveDialog } from '../../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import { openWorkflowAtom } from '../../state/openTab';
import { batchCountAtom, dryRunPreviewAtom, resumeCheckpointAtom, resumeCheckpointsAtom, runSubmittingAtom } from '../../state/runAtoms';
import { canvasRunScopeAtom, getRuns, olderRunsAtom, setRuns } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';
import { runFeedback } from '../runFeedback/runFeedback';
import { QueueModeRunner } from './QueueModeRunner';
import { revealRunAtom } from './runDetail';
import { useRunControls, type RunControlsInput } from './useRunControls';

type SubmitWorkflowRun = typeof import('./runSubmission').submitWorkflowRun;
const submission = vi.hoisted(() => ({ submitWorkflowRun: vi.fn<SubmitWorkflowRun>(async () => ['run-1']) }));
const located = vi.hoisted(() => ({ locateNode: vi.fn(async () => true) }));
vi.mock('../issues/locateNode', () => located);
vi.mock('./runSubmission', async importOriginal => ({ ...(await importOriginal<typeof import('./runSubmission')>()), ...submission }));

const store = getDefaultStore();
const t = ((key: string) => key) as unknown as TFunction;
const flow = (name: string, value = 'a'): Workflow => ({
  id: 'wf', version: '1', app: 'bionodulo', name, description: '',
  nodes: [{ id: 'step', type: 'fastqc', position: [0, 0], params: { value } }], edges: [],
});
const cloudRuns = { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn(), canvasSources: new Map() } as unknown as CloudRunMonitor;

function input(patch: Partial<RunControlsInput> = {}): RunControlsInput {
  return {
    editorMode: false, objectInfo: {}, workflow: flow('First'),
    submission: { validate: vi.fn(), resolve: vi.fn(), submit: vi.fn() }, cloudRuns,
    cloudAccount: { signedIn: true, configured: true, signInDialog: null },
    openCloudWorkflow: vi.fn(async () => true), addWorkflow: vi.fn(() => 'copy'), canvasRef: { current: null },
    nodeNames: new Map(), t, ...patch,
  };
}

beforeEach(() => submission.submitWorkflowRun.mockClear());
afterEach(() => {
  store.set(dryRunPreviewAtom, false);
  store.set(resumeCheckpointsAtom, {});
  store.set(batchCountAtom, 1);
  store.set(openWorkflowAtom, null);
  store.set(queueModeAtom, 'manual');
  store.set(cloudConfigAtom, null);
  vi.useRealTimers();
});

describe('the run controls', () => {
  it('run the open workflow as it is when pressed, with the run menu\'s batch, dry run and checkpoint', async () => {
    const { result, rerender } = renderHook((props: RunControlsInput) => useRunControls(props), { initialProps: input() });
    const controls = result.current;
    rerender(input({ workflow: flow('Edited') }));
    expect(result.current.run).toBe(controls.run);

    const checkpoint = { id: 'cp' } as unknown as CheckpointRecord;
    store.set(openWorkflowAtom, flow('Edited'));
    store.set(batchCountAtom, 3);
    store.set(dryRunPreviewAtom, true);
    store.set(resumeCheckpointAtom, { label: 'run-1 / align', checkpoint });
    await act(async () => { await result.current.run(); });
    expect(submission.submitWorkflowRun).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ workflow: expect.objectContaining({ name: 'Edited' }), mode: 'local', batch: 3, dryRun: true, resumeCheckpoint: checkpoint }),
      expect.objectContaining({ editorMode: false, cloudRuns }),
    );
    expect(submission.submitWorkflowRun.mock.calls[0][0]).not.toHaveProperty('trigger', 'auto');

    await act(async () => { await result.current.runAuto(); });
    expect(submission.submitWorkflowRun.mock.calls[1][0]).toMatchObject({ trigger: 'auto' });
    await act(async () => { await result.current.runSelected(['step']); });
    expect(submission.submitWorkflowRun.mock.calls[2][0]).toMatchObject({ targetNodes: ['step'], mode: 'local' });
  });

  describe('and a checkpoint chosen to resume from', () => {
    const checkpoint = { node_id: 'step', run_id: 'run-0' } as CheckpointRecord;
    const later = { label: 'run-1 / step', checkpoint: { ...checkpoint, run_id: 'run-1' } };
    const valid: WorkflowValidation = { valid: true, errors: [] };
    const validate = vi.fn(async () => valid);
    const queue = vi.fn(async (_workflow: Workflow, options: RunOptions) => (
      { run_id: `run-${queue.mock.calls.length}`, status: options.dry_run ? 'dry_run' : 'pending' } as unknown as RunRecord));
    /** What reached the engine: the workflow, the value of its step and the checkpoint. */
    const sent = () => queue.mock.calls.map(([workflow, options]) => [workflow.id, workflow.nodes[0].params.value, options.resume_checkpoint ?? null]);
    const show = (workflow: Workflow) => {
      store.set(openWorkflowAtom, workflow);
      return input({ workflow, submission: { validate, resolve: vi.fn(async () => ({ execution_ready: true } as never)), submit: queue } });
    };
    function choose(workflow: Workflow) {
      const view = renderHook((props: RunControlsInput) => useRunControls(props), { initialProps: show(workflow) });
      store.set(resumeCheckpointAtom, { label: 'run-0 / step', checkpoint });
      return { ...view, open: (next: Workflow) => view.rerender(show(next)), press: () => act(async () => { await view.result.current.run(); }) };
    }
    /** Presses Run while the engine does not answer the check, and returns the button of the message that says so. */
    async function pressUnchecked(press: () => Promise<void>) {
      validate.mockResolvedValueOnce({ valid: false, errors: [], unavailable: true });
      const before = queue.mock.calls.length;
      await press();
      expect(queue).toHaveBeenCalledTimes(before);
      const runAnyway = getNotificationsSnapshot()[0].actions![0].onClick;
      return () => act(async () => {
        runAnyway();
        await vi.waitFor(() => expect(queue).toHaveBeenCalledTimes(before + 1));
        await vi.waitFor(() => expect(store.get(runSubmittingAtom)).toBe(false));
      });
    }
    const other = { ...flow('Copy'), id: 'wf-copy' };

    // The checkpoint is taken away where a run is queued, so these go through the real submission.
    beforeEach(async () => {
      const real = await vi.importActual<typeof import('./runSubmission')>('./runSubmission');
      submission.submitWorkflowRun.mockImplementation(real.submitWorkflowRun);
      validate.mockClear();
      queue.mockClear();
    });
    afterEach(() => {
      submission.submitWorkflowRun.mockImplementation(async () => ['run-1']);
      runFeedback.reset();
      dismissAllNotifications();
      act(() => setRuns([]));
    });

    it('use it for one run: after an edit the next one starts from the beginning', async () => {
      const { open, press } = choose(flow('First', '20'));
      await press();
      expect(store.get(resumeCheckpointAtom)).toBeNull();
      open(flow('First', '30'));
      await press();
      expect(sent()).toEqual([['wf', '20', checkpoint], ['wf', '30', null]]);
    });

    it('use it for every copy of a batch: they are one press', async () => {
      const { press } = choose(flow('First'));
      store.set(batchCountAtom, 2);
      await press();
      await press();
      expect(sent().map(([, , from]) => from)).toEqual([checkpoint, checkpoint, null, null]);
    });

    it('leave it with its workflow: a run of another tab neither uses it nor takes it away', async () => {
      const { open, press } = choose(flow('First'));
      open(other);
      expect(store.get(resumeCheckpointAtom)).toBeNull();
      await press();
      open(flow('First'));
      expect(store.get(resumeCheckpointAtom)?.label).toBe('run-0 / step');
      await press();
      expect(sent()).toEqual([['wf-copy', 'a', null], ['wf', 'a', checkpoint]]);
    });

    it('never use it for a run a queue mode starts, nor for Run selected', async () => {
      const { result, press } = choose(flow('First'));
      await act(async () => { await result.current.runAuto(); });
      await act(async () => { await result.current.runSelected(['step']); });
      expect(sent()).toEqual([['wf', 'a', null], ['wf', 'a', null]]);
      await press();
      expect(sent()[2]).toEqual(['wf', 'a', checkpoint]);
    });

    it('keep it when nothing was started, by a refusal, a failed request or a dry run', async () => {
      const { press } = choose(flow('First'));
      validate.mockResolvedValueOnce({ valid: false, errors: ['a cycle'] });
      await press();
      expect(queue).not.toHaveBeenCalled();
      queue.mockRejectedValueOnce(new Error('offline'));
      await press();
      store.set(dryRunPreviewAtom, true);
      await press();
      expect(store.get(resumeCheckpointAtom)?.checkpoint).toBe(checkpoint);
      store.set(dryRunPreviewAtom, false);
      await press();
      expect(sent().map(([, , from]) => from)).toEqual([checkpoint, checkpoint, checkpoint]);
      expect(store.get(resumeCheckpointAtom)).toBeNull();
    });

    it('keep another one that was chosen while the run was being sent', async () => {
      const { press } = choose(flow('First'));
      queue.mockImplementationOnce(async () => {
        store.set(resumeCheckpointAtom, later);
        return { run_id: 'run-2', status: 'pending' } as RunRecord;
      });
      await press();
      expect(store.get(resumeCheckpointAtom)).toBe(later);
    });

    it('use it once when the engine could not check the workflow and the person runs it anyway', async () => {
      const { open, press } = choose(flow('First', '20'));
      const runAnyway = await pressUnchecked(press);
      expect(store.get(resumeCheckpointAtom)?.checkpoint).toBe(checkpoint);
      await runAnyway();
      expect(store.get(resumeCheckpointAtom)).toBeNull();
      open(flow('First', '30'));
      await press();
      expect(sent()).toEqual([['wf', '20', checkpoint], ['wf', '30', null]]);
    });

    it.each([
      ['none when it was cleared', null, null],
      ['the one chosen instead', later, later.checkpoint],
    ])('let Run anyway take the choice as it is by then: %s', async (_name, choice, from) => {
      const { press } = choose(flow('First'));
      const runAnyway = await pressUnchecked(press);
      store.set(resumeCheckpointAtom, choice);
      await runAnyway();
      expect(sent()).toEqual([['wf', 'a', from]]);
      expect(store.get(resumeCheckpointAtom)).toBeNull();
    });

    it('let Run anyway leave alone a checkpoint chosen after a press without one', async () => {
      const { press } = choose(flow('First'));
      store.set(resumeCheckpointAtom, null);
      const runAnyway = await pressUnchecked(press);
      store.set(resumeCheckpointAtom, later);
      await runAnyway();
      expect(sent()).toEqual([['wf', 'a', null]]);
      expect(store.get(resumeCheckpointAtom)).toBe(later);
    });
  });

  it.each([
    ['a run of selected steps for those steps', ['step'], ['step']],
    ['a run of the whole workflow for all of it', [], undefined],
  ])('answer Retry with the workflow as it is now: %s', async (_name, stored, targetNodes) => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(
      JSON.stringify({ workflow: flow('First', 'wrong'), result: { metadata: { target_nodes: stored } } }),
      { headers: { 'Content-Type': 'application/json' } },
    )));
    const corrected = flow('First', 'right');
    const { result } = renderHook(() => useRunControls(input({ workflow: corrected })));
    const retried = result.current.panel.onRetryRun!({
      run_id: 'failed', workflow_id: 'wf', workflow_name: 'First', status: 'error', node_statuses: [],
      execution_plan: [], node_outputs: {}, previews: {}, artifacts: {},
    });
    const [dialog] = await vi.waitFor(() => {
      expect(getDialogSnapshot()).toHaveLength(1);
      return getDialogSnapshot();
    });
    resolveDialog(dialog.id, 'now');
    await expect(retried).resolves.toBe('run-1');
    expect(submission.submitWorkflowRun).toHaveBeenCalledOnce();
    expect(submission.submitWorkflowRun.mock.calls[0][0]).toEqual({ workflow: corrected, mode: 'local', targetNodes });
    vi.unstubAllGlobals();
  });

  it('send every run of the hosted editor to the cloud, and give its Runs panel no queue to change', () => {
    const { result } = renderHook(() => useRunControls(input({ editorMode: true })));
    void result.current.run();
    expect(submission.submitWorkflowRun.mock.calls[0][0]).toMatchObject({ mode: 'cloud' });
    expect(result.current.panel).toMatchObject({ allowCompare: false, outputFolders: false, olderRuns: false });
    for (const handler of ['onMoveRun', 'onClearQueue', 'onClearHistory', 'onDeleteHistoryEntry'] as const) {
      expect(result.current.panel[handler]).toBeUndefined();
    }
  });

  it('let the local Runs panel read older runs, and take a deleted one off whichever list has it', async () => {
    const record = (run_id: string): RunRecord => ({
      run_id, workflow_name: 'Flow', status: 'completed', node_statuses: [], execution_plan: [], node_outputs: {}, previews: {}, artifacts: {},
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { headers: { 'Content-Type': 'application/json' } })));
    setRuns([record('new')]);
    store.set(olderRunsAtom, [record('old'), record('older')]);
    const { result } = renderHook(() => useRunControls(input()));
    expect(result.current.panel).toMatchObject({ olderRuns: true });
    await act(async () => { await result.current.panel.onDeleteHistoryEntry!(record('old')); });
    expect(getRuns().map(run => run.run_id)).toEqual(['new']);
    expect(store.get(olderRunsAtom).map(run => run.run_id)).toEqual(['older']);
    setRuns([]);
    store.set(olderRunsAtom, []);
    vi.unstubAllGlobals();
  });

  it('ask for a cloud account before the desktop runs on the cloud', async () => {
    const signInDialog = vi.fn();
    const { result } = renderHook(() => useRunControls(input({ cloudAccount: { signedIn: false, configured: true, signInDialog } })));
    await act(async () => { await result.current.runOnCloud(); });
    expect(signInDialog).toHaveBeenCalledOnce();
    expect(submission.submitWorkflowRun).not.toHaveBeenCalled();
  });

  it('tell the canvas which workflow\'s run it paints', () => {
    const workflow = flow('Painted');
    renderHook(() => useRunControls(input({ workflow })));
    expect(store.get(canvasRunScopeAtom)).toMatchObject({ workflow, editorMode: false });
  });

  it('point a run message at a step only for a run of the open tab, and at the Runs panel for one of a copied tab', () => {
    const record = (run_id: string, workflow_id?: string): RunRecord => ({
      run_id, workflow_id, workflow_name: 'Flow', status: 'completed', node_statuses: [{ node_id: 'step', status: 'completed' }],
      execution_plan: ['step'], node_outputs: {}, previews: {}, artifacts: {},
    });
    const setHost = vi.spyOn(runFeedback, 'setHost');
    renderHook(() => useRunControls(input()));
    const host = setHost.mock.lastCall![0]!;
    setHost.mockRestore();
    act(() => setRuns([record('of-a-program'), record('of-the-copy', 'wf-copy'), record('own', 'wf')]));

    for (const show of [host.showResults, (runId: string) => host.showNode('step', runId)]) {
      located.locateNode.mockClear();
      act(() => show('own'));
      expect(located.locateNode).toHaveBeenCalledExactlyOnceWith({ nodeId: 'step' });
      for (const runId of ['of-the-copy', 'of-a-program']) {
        act(() => show(runId));
        expect(store.get(revealRunAtom)).toMatchObject({ runId });
      }
      expect(located.locateNode).toHaveBeenCalledOnce();
    }
    act(() => setRuns([]));
  });
});

describe('the queue mode runner', () => {
  it('runs the open tab once after an edit in "On change" mode, and not in the hosted editor', async () => {
    vi.useFakeTimers();
    store.set(queueModeAtom, 'change');
    store.set(openWorkflowAtom, flow('Open'));
    const triggerRun = vi.fn(async () => []);
    render(<QueueModeRunner triggerRun={triggerRun} />);
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();

    act(() => store.set(openWorkflowAtom, flow('Open', 'edited')));
    // A move, or the same values again, is no edit of what runs.
    act(() => store.set(openWorkflowAtom, flow('Open', 'edited')));
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledOnce();

    act(() => store.set(cloudConfigAtom, { editorMode: true } as CloudConfig));
    act(() => store.set(openWorkflowAtom, flow('Open', 'edited in the cloud')));
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledOnce();
  });
});

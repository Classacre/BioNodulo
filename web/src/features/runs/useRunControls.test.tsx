import { act, render, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CheckpointRecord } from '../../hooks/workflow/useWorkflowRuntimeArtifacts';
import { queueModeAtom } from '../../hooks/workflow/useQueueMode';
import { cloudConfigAtom, type CloudConfig } from '../../state/appAtoms';
import { openWorkflowAtom } from '../../state/openTab';
import { batchCountAtom, dryRunPreviewAtom, resumeCheckpointAtom, resumeCheckpointsAtom } from '../../state/runAtoms';
import { canvasRunScopeAtom, getRuns, olderRunsAtom, setRuns } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';
import { runFeedback } from '../runFeedback/runFeedback';
import { QueueModeRunner } from './QueueModeRunner';
import { revealRunAtom } from './runDetail';
import { useRunControls, type RunControlsInput } from './useRunControls';

const submission = vi.hoisted(() => ({ submitWorkflowRun: vi.fn(async () => ['run-1']) }));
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
    const sent = () => (submission.submitWorkflowRun.mock.calls as unknown as Array<[{ workflow: Workflow; resumeCheckpoint?: unknown }]>)
      .map(([request]) => [request.workflow.id, request.resumeCheckpoint ?? null]);
    const show = (workflow: Workflow) => {
      store.set(openWorkflowAtom, workflow);
      return input({ workflow });
    };
    function choose(workflow: Workflow) {
      const view = renderHook((props: RunControlsInput) => useRunControls(props), { initialProps: show(workflow) });
      store.set(resumeCheckpointAtom, { label: 'run-0 / step', checkpoint });
      return { ...view, open: (next: Workflow) => view.rerender(show(next)), press: () => act(async () => { await view.result.current.run(); }) };
    }
    const other = { ...flow('Copy'), id: 'wf-copy' };

    it('use it for one run: after an edit the next one starts from the beginning', async () => {
      const { open, press } = choose(flow('First', '20'));
      await press();
      expect(store.get(resumeCheckpointAtom)).toBeNull();
      open(flow('First', '30'));
      await press();
      expect(sent()).toEqual([['wf', checkpoint], ['wf', null]]);
    });

    it('leave it with its workflow: a run of another tab neither uses it nor takes it away', async () => {
      const { open, press } = choose(flow('First'));
      open(other);
      expect(store.get(resumeCheckpointAtom)).toBeNull();
      await press();
      open(flow('First'));
      expect(store.get(resumeCheckpointAtom)?.label).toBe('run-0 / step');
      await press();
      expect(sent()).toEqual([['wf-copy', null], ['wf', checkpoint]]);
    });

    it('never use it for a run a queue mode starts, nor for Run selected', async () => {
      const { result, press } = choose(flow('First'));
      await act(async () => { await result.current.runAuto(); });
      await act(async () => { await result.current.runSelected(['step']); });
      expect(sent()).toEqual([['wf', null], ['wf', null]]);
      await press();
      expect(sent()[2]).toEqual(['wf', checkpoint]);
    });

    it('keep it when nothing was started, by a refusal or a dry run', async () => {
      const { press } = choose(flow('First'));
      submission.submitWorkflowRun.mockResolvedValueOnce([]);
      await press();
      expect(store.get(resumeCheckpointAtom)?.checkpoint).toBe(checkpoint);
      await press();
      expect(sent()).toEqual([['wf', checkpoint], ['wf', checkpoint]]);
      expect(store.get(resumeCheckpointAtom)).toBeNull();
    });

    it('keep another one that was chosen while the run was being sent', async () => {
      const { press } = choose(flow('First'));
      const later = { label: 'run-1 / step', checkpoint: { ...checkpoint, run_id: 'run-1' } };
      submission.submitWorkflowRun.mockImplementationOnce(async () => {
        store.set(resumeCheckpointAtom, later);
        return ['run-2'];
      });
      await press();
      expect(store.get(resumeCheckpointAtom)).toBe(later);
    });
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

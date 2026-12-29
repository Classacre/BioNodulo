import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { atom } from 'jotai';
import {
  addRun, canvasRunAtom, canvasRunScopeAtom, getRuns, latestRunAtom, nodeStatusAtomFamily, openWorkflowRunIdsAtom,
  nodeStatusMapAtom, normalizeNodeStatus, normalizeNodeStatuses, olderRunsAtom, queuedRunCountAtom, setNodeRunStatus, setRuns,
  skipReasonFromEvent, subscribeRuns, updateRun,
} from '../state/runs';
import { nodeResultAtomFamily } from '../features/runFeedback/runResults';
import { cloudRunWorkflowKey } from '../utils/cloudRunStatus';
import type { RunRecord, Workflow } from '../types';

const store = getDefaultStore();

const pendingRun: RunRecord = {
  run_id: 'fast-run', workflow_name: 'Tiny workflow', status: 'pending',
  node_statuses: [], execution_plan: ['input', 'normalize'], node_outputs: {}, previews: {}, artifacts: {},
  start_time: '2026-09-19T12:00:01.000Z',
};

/** A run of the open workflow (`wf-1`) unless the patch says otherwise. */
function run(patch: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return { workflow_id: 'wf-1', workflow_name: 'wf', status: 'completed', node_statuses: [], execution_plan: [], node_outputs: {},
    previews: {}, artifacts: {}, ...patch };
}

const workflow = { id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'Flow', nodes: [], edges: [] } as unknown as Workflow;

beforeEach(() => {
  setRuns([]);
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
});

describe('local run registration and event ordering', () => {
  it.each(['completed', 'error', 'cancelled'] as const)('retains an early %s event when the pending submission response arrives later', status => {
    updateRun('fast-run', {
      status,
      start_time: '2026-09-19T12:00:00.000Z',
      end_time: '2026-09-19T12:00:00.044Z',
      node_statuses: [{ node_id: 'input', status: 'completed' }, { node_id: 'normalize', status: 'cached' }],
      previews: { normalize: 'cached.tsv' },
      execution_plan: ['input'],
    });
    addRun(pendingRun);
    expect(getRuns()).toHaveLength(1);
    expect(getRuns()[0]).toMatchObject({
      status, workflow_name: 'Tiny workflow',
      start_time: '2026-09-19T12:00:00.000Z', end_time: '2026-09-19T12:00:00.044Z',
      execution_plan: ['input', 'normalize'], previews: { normalize: 'cached.tsv' },
      node_statuses: [{ node_id: 'input', status: 'completed' }, { node_id: 'normalize', status: 'cached' }],
    });
    // Repeated registration or a late start must not revive a terminal run.
    addRun(pendingRun);
    updateRun('fast-run', { status: 'running' });
    expect(getRuns()).toHaveLength(1);
    expect(getRuns()[0].status).toBe(status);
  });

  it('merges same-batch start/registration/finish updates without dropping the run or its plan', () => {
    updateRun('fast-run', { status: 'running' });
    addRun(pendingRun);
    updateRun('fast-run', { status: 'completed' });
    expect(getRuns()).toHaveLength(1);
    expect(getRuns()[0].status).toBe('completed');
    expect(getRuns()[0].execution_plan).toEqual(['input', 'normalize']);
  });

  it('replaces a stale graph plan with immutable cloud submission IDs', () => {
    addRun({ ...pendingRun, execution_plan: ['current-saved-node'],
      node_statuses: [{ node_id: 'current-saved-node', status: 'completed' }], options: { cloud: true } });
    updateRun('fast-run', {
      cloud_workflow_context: { schemaVersion: 1, workflowName: 'Submitted graph', executionNodeIds: ['old-a', 'old-b'] },
      execution_plan: ['old-a', 'old-b'], node_statuses: [{ node_id: 'old-a', status: 'completed' }, { node_id: 'old-b', status: 'running' }],
    });
    expect(getRuns()[0].execution_plan).toEqual(['old-a', 'old-b']);
    expect(getRuns()[0].node_statuses.map(node => node.node_id)).toEqual(['old-a', 'old-b']);
  });

  it('drops unobserved legacy IDs and does not retain an inferred completion', () => {
    addRun({ ...pendingRun, options: { cloud: true },
      node_statuses: [{ node_id: 'input', status: 'completed' }, { node_id: 'normalize', status: 'completed' }] });
    updateRun('fast-run', {
      cloud_workflow_context: null, execution_plan: ['input'], node_statuses: [{ node_id: 'input', status: 'running' }],
    });
    expect(getRuns()[0].execution_plan).toEqual(['input']);
    expect(getRuns()[0].node_statuses).toEqual([{ node_id: 'input', status: 'running' }]);
  });

  it('labels unknown legacy runs by stable ID while retaining a captured submission name', () => {
    addRun({ ...pendingRun, run_id: 'legacy-run-1234567890', workflow_name: '', options: { cloud: true } });
    expect(getRuns()[0].workflow_name).toBe('Cloud run legacy-r...7890');
    addRun({ ...pendingRun, workflow_name: 'Captured submission', options: { cloud: true } });
    addRun({ ...pendingRun, workflow_name: '', options: { cloud: true } });
    expect(getRuns().find(record => record.run_id === pendingRun.run_id)?.workflow_name).toBe('Captured submission');
  });
});

describe('node status writes', () => {
  it('records a node status and its error on a known run only', () => {
    addRun(run({ run_id: 'r1', status: 'running' }));
    setNodeRunStatus('r1', 'a', 'running');
    setNodeRunStatus('r1', 'a', 'error', 'bad input');
    setNodeRunStatus('missing', 'a', 'completed');
    expect(getRuns()).toHaveLength(1);
    expect(getRuns()[0].node_statuses).toEqual([{ node_id: 'a', status: 'error', error: 'bad input' }]);
  });

  it('records times, skip reasons and outputs with the status', () => {
    addRun(run({ run_id: 'r1', status: 'running' }));
    setNodeRunStatus('r1', 'a', 'running', undefined, { started_at: '2026-11-12T10:00:00.000Z' });
    setNodeRunStatus('r1', 'a', 'completed', undefined, { ended_at: '2026-11-12T10:00:03.000Z', outputs: { result: 'HELLO' } });
    setNodeRunStatus('r1', 'b', 'skipped', undefined, { skip_reason: 'upstream-failed' });
    expect(getRuns()[0].node_statuses).toEqual([
      { node_id: 'a', status: 'completed', started_at: '2026-11-12T10:00:00.000Z', ended_at: '2026-11-12T10:00:03.000Z' },
      { node_id: 'b', status: 'skipped', skip_reason: 'upstream-failed' },
    ]);
    expect(getRuns()[0].node_outputs).toEqual({ a: { result: 'HELLO' } });
  });
});

describe('node status words', () => {
  it('reads engine, history and event words as the same statuses', () => {
    expect(normalizeNodeStatus('failed')).toEqual({ status: 'error' });
    expect(normalizeNodeStatus('error')).toEqual({ status: 'error' });
    expect(normalizeNodeStatus('skipped_cancelled')).toEqual({ status: 'skipped', skip_reason: 'upstream-failed' });
    expect(normalizeNodeStatus('cancelled')).toEqual({ status: 'skipped', skip_reason: 'cancelled' });
    expect(normalizeNodeStatus('muted')).toEqual({ status: 'skipped', skip_reason: 'muted' });
    expect(normalizeNodeStatus('resumed')).toEqual({ status: 'completed' });
    expect(normalizeNodeStatus('unknown')).toBeNull();
    expect(normalizeNodeStatus(3)).toBeNull();
    expect(skipReasonFromEvent('skipped_cancelled')).toBe('upstream-failed');
    expect(skipReasonFromEvent('inactive_branch')).toBe('inactive-branch');
    expect(skipReasonFromEvent('off')).toBeUndefined();
  });

  it('normalizes a history list and drops entries it cannot read', () => {
    expect(normalizeNodeStatuses([
      { node_id: 'a', status: 'completed', type: 'string_primitive' },
      { node_id: 'b', status: 'failed', error: 'Execution failed for b: boom' },
      { node_id: 'c', status: 'skipped_cancelled' },
      { node_id: 'd', status: 'unknown' },
      { status: 'completed' },
      'junk',
    ])).toEqual([
      { node_id: 'a', status: 'completed', type: 'string_primitive' },
      { node_id: 'b', status: 'error', error: 'Execution failed for b: boom' },
      { node_id: 'c', status: 'skipped', skip_reason: 'upstream-failed' },
    ]);
    expect(normalizeNodeStatuses(undefined)).toEqual([]);
  });
});

describe('derived run state', () => {
  it('paints the newest local run on the canvas, and no local run in the hosted editor', () => {
    setRuns([run({ run_id: 'new', node_statuses: [{ node_id: 'a', status: 'completed' }] }), run({ run_id: 'old' })]);
    expect(store.get(canvasRunAtom)?.run_id).toBe('new');
    store.set(canvasRunScopeAtom, { workflow, editorMode: true, cloudSources: new Map() });
    expect(store.get(canvasRunAtom)).toBeNull();
  });

  it('keeps the results of the open workflow when another client starts a run', () => {
    setRuns([run({ run_id: 'mine', node_statuses: [{ node_id: 'a', status: 'error', error: 'boom' }] })]);
    // Another tab, an agent or a collaborator: its run reaches this editor
    // only through events, which name no workflow.
    updateRun('foreign', { status: 'running', node_statuses: [{ node_id: 'a', status: 'running' }] });
    expect(getRuns()[0].run_id).toBe('foreign');
    expect(store.get(canvasRunAtom)?.run_id).toBe('mine');
    expect(store.get(nodeResultAtomFamily('a'))).toMatchObject({ runId: 'mine', status: 'error', error: 'boom' });

    // Once the engine names its workflow, a run of another workflow still stays off the canvas.
    updateRun('foreign', { workflow_id: 'wf-other', status: 'completed' });
    expect(store.get(canvasRunAtom)?.run_id).toBe('mine');

    // A newer run of the open workflow, from anywhere, is the one to show.
    updateRun('also-mine', { workflow_id: 'wf-1', status: 'running' });
    expect(store.get(canvasRunAtom)?.run_id).toBe('also-mine');
  });

  it('shows no local run on a workflow that has none', () => {
    setRuns([run({ run_id: 'other', workflow_id: 'wf-other' }), run({ run_id: 'unknown', workflow_id: undefined })]);
    expect(store.get(canvasRunAtom)).toBeNull();
  });

  it('knows the older runs of the open workflow too, and leaves out one that names no workflow', () => {
    setRuns([run({ run_id: 'mine' }), run({ run_id: 'other', workflow_id: 'wf-other' }), run({ run_id: 'unknown', workflow_id: undefined })]);
    store.set(olderRunsAtom, [run({ run_id: 'mine-old' }), run({ run_id: 'other-old', workflow_id: 'wf-other' })]);
    expect([...store.get(openWorkflowRunIdsAtom)]).toEqual(['mine', 'mine-old']);
    expect(store.get(canvasRunAtom)?.run_id).toBe('mine');
    store.set(olderRunsAtom, []);
  });

  it('keeps which workflow a run belongs to through updates that do not name it', () => {
    addRun(run({ run_id: 'r1', status: 'pending' }));
    updateRun('r1', { status: 'running' });
    expect(getRuns()[0].workflow_id).toBe('wf-1');
  });

  it('paints a cloud run only while the open graph is the one it was submitted from', () => {
    const cloudRun = run({ run_id: 'cloud', workflow_id: 'wf-1', options: { cloud: true } });
    setRuns([cloudRun, run({ run_id: 'local' })]);
    store.set(canvasRunScopeAtom, { workflow, editorMode: true, cloudSources: new Map([['cloud', cloudRunWorkflowKey(workflow)]]) });
    expect(store.get(canvasRunAtom)?.run_id).toBe('cloud');
    const edited = { ...workflow, name: 'Edited', nodes: [{ id: 'n', type: 'x', position: { x: 0, y: 0 }, params: { v: 1 } }] } as unknown as Workflow;
    store.set(canvasRunScopeAtom, { workflow: edited, editorMode: true, cloudSources: new Map([['cloud', cloudRunWorkflowKey(workflow)]]) });
    expect(store.get(canvasRunAtom)).toBeNull();
  });

  it('notifies a node only when its own status or error changes', () => {
    setRuns([run({ run_id: 'r1', status: 'running', node_statuses: [{ node_id: 'a', status: 'running' }, { node_id: 'b', status: 'pending' }] })]);
    const aStatus = vi.fn();
    const bError = vi.fn();
    const map = vi.fn();
    const stops = [
      store.sub(nodeStatusAtomFamily('a'), aStatus),
      store.sub(nodeResultAtomFamily('b'), bError),
      store.sub(nodeStatusMapAtom, map),
    ];
    expect(nodeStatusAtomFamily('a')).toBe(nodeStatusAtomFamily('a'));

    updateRun('r1', { previews: { a: 'plot.png' } });
    expect(aStatus).not.toHaveBeenCalled();
    expect(map).not.toHaveBeenCalled();

    setNodeRunStatus('r1', 'b', 'error', 'boom');
    expect(aStatus).not.toHaveBeenCalled();
    expect(bError).toHaveBeenCalledTimes(1);
    expect(map).toHaveBeenCalledTimes(1);
    expect(store.get(nodeResultAtomFamily('b'))?.error).toBe('boom');
    expect(store.get(nodeResultAtomFamily('a'))?.error).toBeNull();

    setNodeRunStatus('r1', 'a', 'completed');
    expect(aStatus).toHaveBeenCalledTimes(1);
    expect(store.get(nodeStatusAtomFamily('a'))).toBe('completed');
    expect(store.get(nodeStatusMapAtom).get('b')).toBe('error');
    stops.forEach(stop => stop());
  });

  it('counts queued runs and republishes the newest run only when its id, status or workflow changes', () => {
    setRuns([run({ run_id: 'r2', status: 'running', workflow_id: undefined }), run({ run_id: 'r1', status: 'pending' }), run({ run_id: 'r0' })]);
    expect(store.get(queuedRunCountAtom)).toBe(2);
    const latest = vi.fn();
    const stop = store.sub(latestRunAtom, latest);
    setNodeRunStatus('r2', 'a', 'running');
    expect(latest).not.toHaveBeenCalled();
    updateRun('r2', { status: 'completed' });
    expect(latest).toHaveBeenCalledTimes(1);
    expect(store.get(latestRunAtom)?.status).toBe('completed');
    expect(store.get(queuedRunCountAtom)).toBe(1);
    // The submit response names the workflow of a run its events listed first.
    updateRun('r2', { workflow_id: 'wf-open' });
    expect(latest).toHaveBeenCalledTimes(2);
    expect(store.get(latestRunAtom)?.workflow_id).toBe('wf-open');
    stop();
  });

  it('lets a run-list subscriber publish to another atom without rendering anything', () => {
    const projection = atom(0);
    const seen = vi.fn();
    const stopProjection = store.sub(projection, () => seen(store.get(projection)));
    const stop = subscribeRuns(() => store.set(projection, getRuns().length));
    addRun(run({ run_id: 'a' }));
    addRun(run({ run_id: 'b' }));
    expect(store.get(projection)).toBe(2);
    expect(seen.mock.calls).toEqual([[1], [2]]);
    stop();
    addRun(run({ run_id: 'c' }));
    expect(store.get(projection)).toBe(2);
    stopProjection();
  });
});

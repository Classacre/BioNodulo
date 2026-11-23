import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  activeRunAtom,
  activeRunProgressAtom,
  hasActiveRunAtom,
  pickActiveRun,
  progressPercent,
  revealRunsOnStart,
  runProgress,
} from '../features/runs/runProgress';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import { setSetting } from '../settings/store';
import { rightDockAtom, runsDrawerOpenAtom } from '../features/layout/dockLayout';
import { canvasRunScopeAtom, setRuns, updateRun } from '../state/runs';
import type { NodeStatus, RunRecord, Workflow } from '../types';

vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: vi.fn(() => Promise.resolve({})),
}));

const store = getDefaultStore();

const workflow: Workflow = {
  id: 'wf-open', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', groups: [], edges: [],
  nodes: [
    { id: 'reads', type: 'input_file', position: [0, 0], params: {}, ui: { title: 'Reads' } },
    { id: 'qc', type: 'fastqc', position: [0, 0], params: {}, node_info: { id: 'fastqc', display_name: 'FastQC', category: 'QC' } as never },
    { id: 'trim', type: 'trimmomatic', position: [0, 0], params: {} },
    { id: 'report', type: 'multiqc', position: [0, 0], params: {} },
  ],
};

function run(patch: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return {
    workflow_id: 'wf-open', workflow_name: 'RNA-seq QC', status: 'running', node_statuses: [], node_outputs: {},
    execution_plan: ['reads', 'qc', 'trim', 'report'], previews: {}, artifacts: {}, ...patch,
  };
}

const statuses = (entries: Record<string, NodeStatus['status']>): NodeStatus[] =>
  Object.entries(entries).map(([node_id, status]) => ({ node_id, status }));

afterEach(() => {
  setRuns([]);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  store.set(rightDockAtom, null);
  setSetting('bionodulo.runs.openOnRun', false);
  runFeedback.setHost(null);
});

describe('the active run of the open tab', () => {
  const own = new Set(['newest-pending', 'other-tab', 'older-pending', 'done', 'going', 'x', 'y']);

  it('is the running run, else the pending run that starts first, of the open workflow only', () => {
    const runs = [
      run({ run_id: 'newest-pending', status: 'pending' }),
      run({ run_id: 'other-tab', workflow_id: 'wf-other' }),
      run({ run_id: 'older-pending', status: 'pending' }),
      run({ run_id: 'done', status: 'completed' }),
    ];
    expect(pickActiveRun(runs, 'wf-open', own)?.run_id).toBe('older-pending');
    expect(pickActiveRun([...runs, run({ run_id: 'going' })], 'wf-open', own)?.run_id).toBe('going');
    expect(pickActiveRun(runs, 'wf-none', own)).toBeNull();
    expect(pickActiveRun(runs, undefined, own)).toBeNull();
    // A run that ended is not active, whatever else it says.
    expect(pickActiveRun([run({ run_id: 'x', status: 'cancelled' }), run({ run_id: 'y', status: 'error' })], 'wf-open', own)).toBeNull();
  });

  it('is never a run of the open workflow that someone else started', () => {
    const runs = [run({ run_id: 'teammate' }), run({ run_id: 'older-pending', status: 'pending' })];
    expect(pickActiveRun(runs, 'wf-open', own)?.run_id).toBe('older-pending');
    expect(pickActiveRun([run({ run_id: 'teammate' })], 'wf-open', own)).toBeNull();
  });

  it('follows the open workflow, the run list and the runs this person started', () => {
    rememberOwnRun('r1');
    setRuns([run({ run_id: 'r1', status: 'pending' }), run({ run_id: 'theirs', status: 'pending' })]);
    expect(store.get(activeRunAtom)).toBeNull();
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    expect(store.get(activeRunAtom)?.run_id).toBe('r1');
    expect(store.get(hasActiveRunAtom)).toBe(true);
    updateRun('r1', { status: 'completed' });
    expect(store.get(activeRunAtom)).toBeNull();
    expect(store.get(hasActiveRunAtom)).toBe(false);
    // Their run became this person's: another window of the profile submitted it.
    store.set(ownRunIdsAtom, new Set(['r1', 'theirs']));
    expect(store.get(activeRunAtom)?.run_id).toBe('theirs');
  });
});

describe('run progress', () => {
  it('counts ended steps of the plan and names the first running one', () => {
    const progress = runProgress(run({
      run_id: 'r1',
      start_time: '2026-11-19T10:00:00.000Z',
      node_statuses: statuses({ reads: 'cached', qc: 'running', trim: 'running', elsewhere: 'completed' }),
    }), workflow);
    expect(progress).toEqual({
      runId: 'r1', status: 'running', completed: 1, total: 4,
      currentNodeId: 'qc', currentNodeTitle: 'FastQC', otherRunningSteps: 1, startedAt: Date.parse('2026-11-19T10:00:00.000Z'),
    });
    // Failed and skipped steps have ended too.
    expect(runProgress(run({ run_id: 'r2', node_statuses: statuses({ reads: 'completed', qc: 'error', trim: 'skipped' }) }), workflow))
      .toMatchObject({ completed: 3, currentNodeId: null, currentNodeTitle: null, otherRunningSteps: 0 });
  });

  it('names a node as the canvas does: its title, its catalogue name, then its type', () => {
    const at = (nodeId: string) => runProgress(run({ run_id: 'r', node_statuses: statuses({ [nodeId]: 'running' }) }), workflow).currentNodeTitle;
    expect(at('reads')).toBe('Reads');
    expect(at('trim')).toBe('trimmomatic');
    runFeedback.setHost({ nodeTitle: id => (id === 'trim' ? 'Trimmomatic' : undefined), showNode: vi.fn(), showResults: vi.fn(), showConsole: vi.fn() });
    expect(at('trim')).toBe('Trimmomatic');
  });

  it('has no total while the plan is unknown, and a pending run is waiting', () => {
    expect(runProgress(run({ run_id: 'r', status: 'pending', execution_plan: [] }), null))
      .toMatchObject({ status: 'pending', completed: 0, total: 0, startedAt: null });
  });

  it('is a whole percent of the plan, and 0 without one', () => {
    expect(progressPercent({ completed: 1, total: 3 })).toBe(33);
    expect(progressPercent({ completed: 3, total: 3 })).toBe(100);
    expect(progressPercent({ completed: 0, total: 0 })).toBe(0);
  });

  it('is re-published only when one of its numbers or the current node changes', () => {
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    rememberOwnRun('r1');
    setRuns([run({ run_id: 'r1', node_statuses: statuses({ reads: 'running' }) })]);
    const seen: unknown[] = [];
    const unsubscribe = store.sub(activeRunProgressAtom, () => seen.push(store.get(activeRunProgressAtom)));
    try {
      // A preview or an output of the running node changes the run, not its progress.
      updateRun('r1', { previews: { reads: '/tmp/reads.png' } });
      updateRun('r1', { node_outputs: { reads: { path: 'a.fq' } } });
      expect(seen).toHaveLength(0);
      updateRun('r1', { node_statuses: statuses({ reads: 'completed', qc: 'running' }) });
      expect(seen).toHaveLength(1);
      expect(store.get(activeRunProgressAtom)).toMatchObject({ completed: 1, currentNodeTitle: 'FastQC' });
    } finally {
      unsubscribe();
    }
  });
});

describe('the Runs panel when a run starts', () => {
  it('stays closed unless the setting asks for it', () => {
    revealRunsOnStart();
    expect(store.get(runsDrawerOpenAtom)).toBe(false);
    setSetting('bionodulo.runs.openOnRun', true);
    revealRunsOnStart();
    expect(store.get(runsDrawerOpenAtom)).toBe(true);
  });
});

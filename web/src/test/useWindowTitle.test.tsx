import { act, render } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { useWindowTitle, windowTitle } from '../features/layout/useWindowTitle';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { canvasRunScopeAtom, setRuns, updateRun } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const store = getDefaultStore();

const workflow: Workflow = {
  id: 'wf-open', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', groups: [], edges: [], nodes: [],
};

function Title({ name, unsaved }: { name: string; unsaved: boolean }) {
  useWindowTitle(name, unsaved);
  return null;
}

function run(patch: Partial<RunRecord> = {}): RunRecord {
  return {
    run_id: 'r1', workflow_id: 'wf-open', workflow_name: 'RNA-seq QC', status: 'running',
    execution_plan: ['a', 'b', 'c', 'd', 'e'], node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'completed' }],
    node_outputs: {}, previews: {}, artifacts: {}, ...patch,
  };
}

describe('the window title', () => {
  beforeEach(() => {
    document.title = 'BioNodulo - Visual Bioinformatics Pipelines';
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    store.set(ownRunIdsAtom, new Set(['r1']));
  });

  afterEach(() => {
    setRuns([]);
    store.set(ownRunIdsAtom, new Set<string>());
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  });

  it('is built from the progress, the unsaved mark and the name', () => {
    expect(windowTitle('RNA-seq QC', false, null)).toBe('RNA-seq QC — BioNodulo');
    expect(windowTitle('RNA-seq QC', true, null)).toBe('• RNA-seq QC — BioNodulo');
    expect(windowTitle('RNA-seq QC', true, { completed: 21, total: 50 })).toBe('[42%] • RNA-seq QC — BioNodulo');
    expect(windowTitle('RNA-seq QC', false, { completed: 0, total: 0 })).toBe('[0%] RNA-seq QC — BioNodulo');
  });

  it('names the open workflow and follows the progress of its run', () => {
    const { rerender, unmount } = render(<Title name="RNA-seq QC" unsaved={false} />);
    expect(document.title).toBe('RNA-seq QC — BioNodulo');

    act(() => setRuns([run()]));
    expect(document.title).toBe('[40%] RNA-seq QC — BioNodulo');
    act(() => updateRun('r1', { node_statuses: [{ node_id: 'c', status: 'completed' }] }));
    expect(document.title).toBe('[60%] RNA-seq QC — BioNodulo');

    rerender(<Title name="RNA-seq QC" unsaved />);
    expect(document.title).toBe('[60%] • RNA-seq QC — BioNodulo');

    act(() => updateRun('r1', { status: 'completed' }));
    expect(document.title).toBe('• RNA-seq QC — BioNodulo');

    rerender(<Title name="Variant calling" unsaved={false} />);
    expect(document.title).toBe('Variant calling — BioNodulo');

    // The page's own title comes back when the editor goes.
    unmount();
    expect(document.title).toBe('BioNodulo - Visual Bioinformatics Pipelines');
  });

  it('shows no progress for a run of another tab', () => {
    render(<Title name="RNA-seq QC" unsaved={false} />);
    act(() => setRuns([run({ workflow_id: 'wf-other' })]));
    expect(document.title).toBe('RNA-seq QC — BioNodulo');
  });

  it('shows no progress for a run of the open workflow that someone else started', () => {
    render(<Title name="RNA-seq QC" unsaved={false} />);
    act(() => setRuns([run({ run_id: 'teammate' })]));
    expect(document.title).toBe('RNA-seq QC — BioNodulo');
  });
});

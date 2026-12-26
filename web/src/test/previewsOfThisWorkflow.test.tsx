import { act, cleanup, render, screen, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import NodeDownloadBar from '../components/canvas/NodeDownloadBar';
import NodeLogsPopover from '../components/canvas/NodeLogsPopover';
import NodePreview from '../components/canvas/NodePreview';
import NodeRunBadge from '../features/runFeedback/NodeRunBadge';
import NodeRunResult from '../features/runFeedback/NodeRunResult';
import { handleRunEvent } from '../features/runs/bindRunEvents';
import { flushLogs, setLogs } from '../state/logs';
import { nodeDownloadProgressAtom } from '../state/runAtoms';
import { addRun, canvasRunScopeAtom, olderRunsAtom, setRuns, updateRun } from '../state/runs';
import type { RunRecord, Workflow } from '../types';
import { duplicateWorkflow } from '../utils/duplicateWorkflow';

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()), apiGetText: vi.fn(async () => 'gene\tcount\nTP53\t12\n'),
}));

const store = getDefaultStore();
const t = ((key: string) => key) as unknown as TFunction;
const first: Workflow = {
  id: 'wf-first', version: '2.0', app: 'bionodulo', name: 'Counts', description: '',
  nodes: [{ id: 'sort', type: 'sort_file', position: [0, 0], params: { ascending: true } }], edges: [], outputs: {},
};
// A copied tab keeps the ids of its steps.
const copy = duplicateWorkflow(first, 'wf-copy', 'Counts (2)');

let clock = 0;

/** A finished run in which the step gave a table called after the run. */
function finished(run_id: string, workflow_id: string | undefined, patch: Partial<RunRecord> = {}): RunRecord {
  clock += 1;
  return {
    run_id, workflow_id, status: 'completed', workflow_name: 'Counts', execution_plan: ['sort'],
    node_statuses: [{ node_id: 'sort', status: 'completed' }],
    node_outputs: { sort: { sorted_file: `${run_id}.tsv` } }, previews: { sort: `/runs/${run_id}.tsv` }, artifacts: {},
    end_time: new Date(Date.UTC(2026, 11, 26, 10, clock)).toISOString(), ...patch,
  };
}

function open(workflow: Workflow, editorMode = false): void {
  act(() => store.set(canvasRunScopeAtom, { workflow, editorMode, cloudSources: new Map() }));
}

/** All that a step shows of a run. */
function drawStep() {
  return render(
    <ReactFlowProvider>
      <section aria-label="step">
        <NodeDownloadBar nodeId="sort" />
        <NodeRunBadge nodeId="sort" inactive={false} />
        <NodeRunResult nodeId="sort" />
        <NodePreview nodeId="sort" />
      </section>
    </ReactFlowProvider>,
  );
}

const previewName = () => document.querySelector('.bio-node-preview-name')?.textContent ?? null;
const step = () => screen.getByLabelText('step');

beforeEach(() => {
  setRuns([]);
  store.set(olderRunsAtom, []);
  store.set(nodeDownloadProgressAtom, {});
  setLogs([]);
  open(first);
});
afterEach(() => {
  cleanup();
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
});

describe('a step shows only the results of its own workflow', () => {
  it('keeps the preview of the first tab while the copy runs, and shows each tab its own', () => {
    drawStep();
    act(() => addRun(finished('of-first', first.id)));
    expect(previewName()).toBe('of-first.tsv');

    open(copy);
    expect(step().textContent).toBe('');
    act(() => addRun(finished('of-copy', copy.id)));
    expect(previewName()).toBe('of-copy.tsv');

    open(first);
    expect(previewName()).toBe('of-first.tsv');
    expect(step().textContent).not.toContain('of-copy');
  });

  it('is not left without its preview by a newer run of another workflow that has none', () => {
    drawStep();
    act(() => {
      addRun(finished('of-first', first.id));
      addRun(finished('of-copy', copy.id, { status: 'running', previews: {}, node_statuses: [{ node_id: 'sort', status: 'running' }] }));
    });
    expect(previewName()).toBe('of-first.tsv');
  });

  it('shows nothing of a run that does not say which workflow it ran', () => {
    drawStep();
    act(() => addRun(finished('of-a-program', undefined)));
    expect(step().textContent).toBe('');

    // Nor in a workflow that has no id itself.
    open({ ...first, id: undefined });
    expect(step().textContent).toBe('');
  });

  it('shows nothing of a run an MCP program started, until the engine says it is of this workflow', () => {
    drawStep();
    act(() => {
      const event = (type: string, data: object) => handleRunEvent({ type, data: { run_id: 'of-mcp', ...data } }, { t, quiet: true });
      event('queue_start', {});
      event('node_start', { node_id: 'sort', node_type: 'sort_file' });
      event('node_download_progress', { node_id: 'sort', downloaded_bytes: 5, total_bytes: 10 });
      event('preview', { node_id: 'sort', path: '/runs/of-mcp.tsv' });
    });
    expect(step().textContent).toBe('');
    expect(within(step()).queryByRole('progressbar')).toBeNull();
    expect(within(step()).queryByRole('img')).toBeNull();

    act(() => updateRun('of-mcp', { workflow_id: first.id }));
    expect(previewName()).toBe('of-mcp.tsv');
    expect(within(step()).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '5');
    expect(within(step()).getByRole('img', { name: 'Running' })).toBeInTheDocument();
  });

  it('still lets the newest run of the step decide, also one without a preview', () => {
    drawStep();
    act(() => addRun(finished('older', first.id)));
    act(() => addRun(finished('newer', first.id)));
    expect(previewName()).toBe('newer.tsv');
    act(() => addRun(finished('failed', first.id, { status: 'error', previews: {}, node_statuses: [{ node_id: 'sort', status: 'error' }] })));
    expect(previewName()).toBeNull();
  });

  it('shows no run of the engine in the hosted editor', () => {
    drawStep();
    act(() => addRun(finished('of-first', first.id)));
    open(first, true);
    expect(previewName()).toBeNull();
  });

  it('draws the download of the run it shows, while the same step of the copy downloads too', () => {
    drawStep();
    const progress = (run_id: string, downloaded_bytes: number, done?: boolean) => handleRunEvent(
      { type: 'node_download_progress', data: { run_id, node_id: 'sort', downloaded_bytes, total_bytes: 100, done } }, { t },
    );
    const running = { status: 'running', previews: {}, node_statuses: [{ node_id: 'sort', status: 'running' }] } as const;
    act(() => {
      addRun(finished('of-first', first.id, { ...running, node_statuses: [...running.node_statuses] }));
      addRun(finished('of-copy', copy.id, { ...running, node_statuses: [...running.node_statuses] }));
      progress('of-first', 20);
      progress('of-copy', 70);
    });
    expect(within(step()).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '20');
    act(() => progress('of-copy', 100, true));
    expect(within(step()).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '20');
    open(copy);
    expect(within(step()).queryByRole('progressbar')).toBeNull();
  });

  it('lists in the log of a step only the lines of this workflow', () => {
    const line = (run_id: string, message: string, minute: number) => ({
      run_id, node_id: 'sort', level: 'info' as const, message, timestamp: `2026-12-26T10:0${minute}:00.000Z`,
    });
    act(() => {
      setRuns([finished('of-a-program', undefined), finished('of-copy', copy.id), finished('of-first', first.id)]);
      setLogs([line('of-first', 'mine', 1), line('of-copy', 'of the copy', 2), line('of-a-program', 'of a program', 3), line('cleared', 'of a run nobody knows', 4)]);
      flushLogs();
    });
    const anchor = { left: 0, top: 0, right: 10, bottom: 10 };
    const popover = render(<NodeLogsPopover nodeId="sort" anchor={anchor} onClose={vi.fn()} />);
    expect(popover.container.querySelectorAll('.node-logs-popover-line')).toHaveLength(1);
    expect(screen.getByText('mine')).toBeInTheDocument();

    act(() => setRuns([finished('of-copy', copy.id)]));
    expect(screen.getByText(/no logs for this node yet/i)).toBeInTheDocument();
  });
});

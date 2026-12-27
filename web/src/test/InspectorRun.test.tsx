import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../i18n';
import InspectorRun, { RUN_TAB_LINES } from '../features/inspector/InspectorRun';
import { workflowParamsHashes } from '../features/runFeedback/runResults';
import { consoleFocusAtom } from '../features/runs/runDetail';
import { consoleOpenAtom } from '../state/layoutAtoms';
import { setLogs } from '../state/logs';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { LogEntry, NodeOutputValue, NodeStatus, RunRecord, Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const apiMocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', () => apiMocks);

const store = getDefaultStore();
const writeText = vi.fn(() => Promise.resolve());
let commands: TestCommands;

const workflow = { id: 'wf', nodes: [{ id: 'align', type: 'bwa_mem', position: [0, 0], params: { k: 19 } }] } as unknown as Workflow;

function runWith(node: NodeStatus, outputs?: Record<string, NodeOutputValue>, status: RunRecord['status'] = 'completed'): void {
  const run: RunRecord = {
    run_id: 'run-7', workflow_id: 'wf', status, workflow_name: 'Align', execution_plan: ['align'],
    node_statuses: [node], node_outputs: outputs ? { align: outputs } : {},
    node_params_hash: workflowParamsHashes(workflow), previews: {}, artifacts: {},
  };
  act(() => {
    store.set(runsAtom, [run]);
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
  });
}

function line(index: number, nodeId = 'align', runId = 'run-7', level: LogEntry['level'] = 'info'): LogEntry {
  return { run_id: runId, node_id: nodeId, level, message: `line ${index}`, timestamp: `2026-11-24T10:00:${String(index % 60).padStart(2, '0')}Z` };
}

beforeEach(async () => {
  await setLanguage('en');
  writeText.mockClear();
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  apiMocks.apiGet.mockReset();
  commands = installTestCommands();
  setLogs([]);
});

afterEach(() => {
  commands.dispose();
  act(() => {
    store.set(runsAtom, []);
    store.set(consoleOpenAtom, false);
  });
  setLogs([]);
  cleanup();
});

describe('the Run tab', () => {
  it('says so when the node has not run', () => {
    act(() => store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() }));
    render(<InspectorRun nodeId="align" localEngine={false} />);
    expect(screen.getByText('This node has not run yet.')).toBeInTheDocument();
  });

  it('shows the whole reason of a failure, wrapped, with Copy, and how long the node ran', async () => {
    const reason = 'bwa: index not found\nlooked in D:/refs/hg38.fa.bwt\nand D:/refs/hg38.fa.pac';
    runWith({
      node_id: 'align', status: 'error', error: `Execution failed for align: ${reason}`,
      started_at: '2026-11-24T10:00:01Z', ended_at: '2026-11-24T10:00:05Z',
    }, undefined, 'error');
    render(<InspectorRun nodeId="align" localEngine={false} />);
    expect(screen.getByText('Why it failed')).toBeInTheDocument();
    // The engine's "Execution failed for <node>:" prefix is not the reason.
    expect(document.querySelector('.inspector-run-reason')?.textContent).toBe(reason);
    expect(screen.getByText('4.0 s')).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Copy reason/ })); });
    expect(writeText).toHaveBeenCalledWith(reason);
  });

  it('lists every output, not the three the node shows', () => {
    runWith({ node_id: 'align', status: 'completed' }, { a: 1, b: 2, c: 3, d: 4, e: '/runs/run-7/align/out.bam' });
    render(<InspectorRun nodeId="align" localEngine={false} />);
    const outputs = screen.getByRole('heading', { name: 'Outputs' }).closest('section')!;
    // Four values that are copied, and the copy sign of the file.
    expect(within(outputs).getAllByRole('button', { name: /^Copy / })).toHaveLength(5);
    expect(within(outputs).getByRole('button', { name: 'out.bam' })).toBeInTheDocument();
    expect(within(outputs).queryByRole('button', { name: /more/ })).toBeNull();
  });

  it(`shows the node's last ${RUN_TAB_LINES} log lines of that run, and opens the console on them`, () => {
    runWith({ node_id: 'align', status: 'completed' });
    setLogs([
      line(0, 'align', 'run-6'),
      ...Array.from({ length: 25 }, (_, index) => line(index + 1)),
      line(40, 'sort'),
      line(41, 'align', 'run-7', 'error'),
    ]);
    render(<InspectorRun nodeId="align" localEngine />);
    const log = screen.getByRole('list', { name: `The last ${RUN_TAB_LINES} log lines` });
    const lines = within(log).getAllByRole('listitem').map(item => item.querySelector('.inspector-log-message')?.textContent);
    expect(lines).toHaveLength(RUN_TAB_LINES);
    expect(lines[0]).toBe('line 7');
    expect(lines[lines.length - 1]).toBe('line 41');
    expect(within(log).getAllByRole('listitem').at(-1)).toHaveClass('is-error');
    // The buffer had the lines, so the engine was not asked.
    expect(apiMocks.apiGet).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Open in console' }));
    expect(store.get(consoleFocusAtom)).toMatchObject({ runId: 'run-7', nodeId: 'align' });
    expect(store.get(consoleOpenAtom)).toBe(true);
  });

  it('asks the engine for the node\'s lines of a finished run the buffer no longer holds', async () => {
    runWith({ node_id: 'align', status: 'error', error: 'boom' }, undefined, 'error');
    apiMocks.apiGet.mockResolvedValue({ logs: [
      { node_id: 'align', level: 'info', message: 'started', timestamp: '2026-11-24T10:00:01Z' },
      { node_id: 'align', level: 'error', message: 'Node failed: boom', timestamp: '2026-11-24T10:00:02Z' },
    ] });
    render(<InspectorRun nodeId="align" localEngine />);
    expect(apiMocks.apiGet).toHaveBeenCalledExactlyOnceWith('/api/runs/run-7/logs?node_id=align&tail=20');
    await waitFor(() => expect(screen.getByText('Node failed: boom')).toBeInTheDocument());
  });

  it('keeps the answer of the engine only for a run that had ended, and asks again for one that was going', async () => {
    // The node is done, the run is not: its log may still grow.
    runWith({ node_id: 'align', status: 'completed' }, undefined, 'running');
    apiMocks.apiGet.mockResolvedValue({ finished_at: null, logs: [
      { node_id: 'align', level: 'info', message: 'early line', timestamp: '2026-11-24T10:00:01Z' },
    ] });
    const going = render(<InspectorRun nodeId="align" localEngine />);
    await waitFor(() => expect(screen.getByText('early line')).toBeInTheDocument());
    going.unmount();

    runWith({ node_id: 'align', status: 'completed' });
    apiMocks.apiGet.mockResolvedValue({ finished_at: '2026-11-24T10:00:09Z', logs: [
      { node_id: 'align', level: 'info', message: 'last line', timestamp: '2026-11-24T10:00:08Z' },
    ] });
    const ended = render(<InspectorRun nodeId="align" localEngine />);
    await waitFor(() => expect(screen.getByText('last line')).toBeInTheDocument());
    ended.unmount();
    render(<InspectorRun nodeId="align" localEngine />);
    expect(screen.getByText('last line')).toBeInTheDocument();
    expect(apiMocks.apiGet).toHaveBeenCalledTimes(2);
  });

  it('does not ask a hosted editor, which has no engine of its own', () => {
    runWith({ node_id: 'align', status: 'completed' });
    render(<InspectorRun nodeId="align" localEngine={false} />);
    expect(apiMocks.apiGet).not.toHaveBeenCalled();
    expect(screen.getByText('No log lines for this node.')).toBeInTheDocument();
  });
});

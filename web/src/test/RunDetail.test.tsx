import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { Provider, getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import RunDetail from '../components/layout/runs/RunDetail';
import { clearRunDetailCache, consoleFocusAtom, hasLoadedRunDetail, parseRunDetail, runDetailNodes } from '../features/runs/runDetail';
import { consoleOpenAtom } from '../state/layoutAtoms';
import { canvasRunScopeAtom } from '../state/runs';
import type { ObjectInfo, RunRecord, Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const apiMocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...await importOriginal<typeof import('../api/client')>(), ...apiMocks }));

const catalog = {
  fastp: { display_name: 'Fastp' },
  bwa_mem: { display_name: 'BWA-MEM' },
  samtools_sort: { display_name: 'Samtools Sort' },
} as unknown as ObjectInfo;

const failedRun: RunRecord = {
  run_id: 'run-7', workflow_id: 'wf-1', status: 'error', workflow_name: 'Align',
  execution_plan: ['trim', 'align', 'sort'],
  node_statuses: [
    { node_id: 'trim', status: 'cached', type: 'fastp' },
    { node_id: 'align', status: 'error', type: 'bwa_mem', started_at: '2026-11-24T10:00:01Z', ended_at: '2026-11-24T10:00:05Z',
      error: 'Execution failed for align: bwa: index not found\nsee log' },
    { node_id: 'sort', status: 'skipped', skip_reason: 'upstream-failed', type: 'samtools_sort' },
  ],
  node_outputs: {}, previews: {}, artifacts: {},
};

const storedRun = {
  run_id: 'run-7',
  run_dir: 'D:/work/runs/run-7',
  workflow: { nodes: [{ id: 'align', type: 'bwa_mem', ui: { title: 'Align reads' } }] },
  result: {
    metadata: {
      nodes: {
        trim: { type: 'fastp', status: 'cached', started_at: 100, finished_at: 100.25 },
        align: { type: 'bwa_mem', status: 'failed', error: 'Execution failed for align: bwa: index not found' },
        sort: { type: 'samtools_sort', status: 'skipped_cancelled' },
      },
    },
  },
};

function workflow(id: string, nodeIds: string[]): Workflow {
  return {
    id, name: 'Align', version: '2.0', app: 'bionodulo', edges: [], outputs: {},
    nodes: nodeIds.map(nodeId => ({ id: nodeId, type: 'bwa_mem', position: [0, 0], params: {} })),
  } as unknown as Workflow;
}

let commands: TestCommands;
const focusNode = vi.fn();

beforeEach(async () => {
  await setLanguage('en');
  clearRunDetailCache();
  apiMocks.apiGet.mockReset();
  apiMocks.apiGet.mockResolvedValue(storedRun);
  focusNode.mockReset();
  commands = installTestCommands({ canvas: { focusNode } as never });
  getDefaultStore().set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
});

afterEach(() => {
  commands.dispose();
});

async function renderDetail(run: RunRecord, outputFolder = true) {
  const view = render(
    <Provider store={getDefaultStore()}>
      <RunDetail run={run} id="detail" objectInfo={catalog} outputFolder={outputFolder} t={i18n.t} locale="en" />
    </Provider>,
  );
  await act(async () => { await Promise.resolve(); });
  return view;
}

describe('runDetailNodes', () => {
  it('lists the nodes in the order they ran, with live durations and stored ones where the live record has none', () => {
    const nodes = runDetailNodes(failedRun, parseRunDetail(storedRun));
    expect(nodes.map(node => [node.nodeId, node.state, node.durationMs])).toEqual([
      ['trim', 'cached', 250],
      ['align', 'error', 4000],
      ['sort', 'skipped', null],
    ]);
    expect(nodes[1].error).toBe('bwa: index not found\nsee log');
    expect(nodes[2].skipReason).toBe('upstream-failed');
  });

  it('calls a node that still runs in a stopped run stopping, and a planned node of an ended run not run', () => {
    const stopped: RunRecord = { ...failedRun, status: 'cancelled', execution_plan: ['a', 'b'], node_statuses: [{ node_id: 'a', status: 'running' }] };
    expect(runDetailNodes(stopped).map(node => node.state)).toEqual(['stopping', 'notRun']);
    const waiting: RunRecord = { ...stopped, status: 'running' };
    expect(runDetailNodes(waiting).map(node => node.state)).toEqual(['running', 'pending']);
  });

  it('keeps what a bypass passed on and why, live and from the stored run', () => {
    const live: RunRecord = { ...failedRun, status: 'completed', execution_plan: ['skip'], node_statuses: [{
      node_id: 'skip', status: 'skipped', skip_reason: 'bypassed', passed: {}, inactive_outputs: ['bam'],
      why_nothing_passed: 'no input of type BAM',
    }] };
    expect(runDetailNodes(live)[0]).toMatchObject({ emptyOutputs: ['bam'], whyNothingPassed: 'no input of type BAM' });
    const stored = parseRunDetail({ result: { metadata: {
      nodes: { skip: { type: 'x', status: 'bypassed' } },
      bypassed: [{ node_id: 'skip', passed: { out: 'in' }, empty_outputs: ['log'], message: 'Bypassed skip: out carries input in; left empty: log' }],
      warnings: [{ node_id: 'skip', cause: 'bypassed', empty_outputs: ['log'], skipped_nodes: ['next'], message: '...' }],
    } } });
    expect(stored.nodes.get('skip')).toMatchObject({ status: 'skipped', skipReason: 'bypassed', passed: { out: 'in' }, emptyOutputs: ['log'] });
    expect(stored.warnings).toEqual([{ nodeId: 'skip', cause: 'bypassed', message: '...', skippedNodes: ['next'], emptyOutputs: ['log'] }]);
    const nothing = parseRunDetail({ result: { metadata: { bypassed: [{ node_id: 'b', passed: {}, message: 'Bypassed b: passed nothing on (no main input)' }] } } });
    expect(nothing.nodes.get('b')?.whyNothingPassed).toBe('no main input');
  });
});

describe('RunDetail', () => {
  it('shows each node with its status and duration, and the failed node open with its full reason', async () => {
    await renderDetail(failedRun);
    const list = screen.getByRole('list', { name: 'Nodes in execution order' });
    const items = within(list).getAllByRole('listitem');
    expect(items.map(item => item.querySelector('.run-detail-node-title')?.textContent)).toEqual(['Fastp', 'Align reads', 'Samtools Sort']);
    expect(within(items[0]).getByRole('img', { name: 'Cached' })).toBeInTheDocument();
    expect(within(items[0]).getByText('0.2 s')).toBeInTheDocument();
    expect(within(items[1]).getByRole('img', { name: 'Failed' })).toBeInTheDocument();
    expect(within(items[1]).getByText('4.0 s')).toBeInTheDocument();
    expect(items[1].querySelector('.run-detail-reason')?.textContent).toBe('bwa: index not found\nsee log');
    expect(within(items[2]).getByText('an earlier step failed')).toBeInTheDocument();
    expect(screen.getByTitle('D:/work/runs/run-7')).toHaveTextContent('D:/work/runs/run-7');
    expect(apiMocks.apiGet).toHaveBeenCalledWith('/api/runs/run-7');
  });

  describe('of a run of which only the summary is listed', () => {
    const summary: RunRecord = { ...failedRun, execution_plan: [], node_statuses: [] };
    const record = {
      ...storedRun, execution_plan: ['trim', 'align', 'sort', 'report'],
      previews: { trim: 'D:/work/runs/run-7/trim/report.html' }, artifacts: { trim: 'D:/work/runs/run-7/trim/report.html' },
    };
    const titles = () => [...document.querySelectorAll('.run-detail-node-title')].map(title => title.textContent);
    const chips = () => [...document.querySelectorAll('.run-detail-chip')].map(chip => chip.textContent);

    it('shows the steps in the order of the stored plan, the outputs and the folder', async () => {
      apiMocks.apiGet.mockResolvedValue(record);
      await renderDetail(summary);
      expect(titles()).toEqual(['Fastp', 'Align reads', 'Samtools Sort', 'report']);
      expect(screen.getByRole('img', { name: 'Not run' })).toBeInTheDocument();
      expect(chips()).toEqual(['report.html']);
      expect(screen.getByTitle('D:/work/runs/run-7')).toBeInTheDocument();
      expect(apiMocks.apiGet).toHaveBeenCalledOnce();
    });

    it('says that it is loading, then only the error when the record cannot be read', async () => {
      let fail: (reason: Error) => void = () => {};
      apiMocks.apiGet.mockReturnValue(new Promise((_, reject) => { fail = reject; }));
      await renderDetail(summary);
      expect(screen.getByText('Loading this run…')).toBeInTheDocument();
      await act(async () => { fail(new Error('offline')); });
      expect(screen.getByRole('alert')).toHaveTextContent('Could not load the details of this run.');
      expect(screen.queryByText('Loading this run…')).not.toBeInTheDocument();
      expect(screen.queryByText('This run has no node plan.')).not.toBeInTheDocument();
    });

    it('says that a run has no plan once its record has none either', async () => {
      apiMocks.apiGet.mockResolvedValue({});
      await renderDetail(summary);
      expect(screen.getByText('This run has no node plan.')).toBeInTheDocument();
    });

    it('does not add stored outputs to those a run has of its own', async () => {
      apiMocks.apiGet.mockResolvedValue(record);
      await renderDetail({ ...failedRun, artifacts: { align: 'D:/work/runs/run-7/align/out.bam' } });
      expect(chips()).toEqual(['out.bam']);
    });
  });

  it('disables Show node with a hint when the open workflow is another one', async () => {
    getDefaultStore().set(canvasRunScopeAtom, { workflow: workflow('wf-other', ['align']), editorMode: false, cloudSources: new Map() });
    await renderDetail(failedRun);
    expect(screen.getByRole('button', { name: /Show node/ })).toBeDisabled();
    expect(screen.getByText('Open this workflow to locate the node')).toBeInTheDocument();
  });

  it('selects the failed node on the canvas when the run came from the open workflow', async () => {
    getDefaultStore().set(canvasRunScopeAtom, { workflow: workflow('wf-1', ['trim', 'align', 'sort']), editorMode: false, cloudSources: new Map() });
    await renderDetail(failedRun);
    const show = screen.getByRole('button', { name: /Show node/ });
    expect(show).toBeEnabled();
    await act(async () => { fireEvent.click(show); });
    expect(focusNode).toHaveBeenCalledWith('align');
  });

  it('opens the console on the failed node lines from View log', async () => {
    getDefaultStore().set(consoleOpenAtom, false);
    await renderDetail(failedRun);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /View log/ })); });
    expect(getDefaultStore().get(consoleFocusAtom)).toMatchObject({ runId: 'run-7', nodeId: 'align' });
    expect(getDefaultStore().get(consoleOpenAtom)).toBe(true);
  });

  it('copies the full reason', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    await renderDetail(failedRun);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Copy reason/ })); });
    expect(writeText).toHaveBeenCalledWith('bwa: index not found\nsee log');
  });

  it('lists the mute and bypass warnings with the nodes they skipped', async () => {
    apiMocks.apiGet.mockResolvedValue({ result: { metadata: {
      nodes: { trim: { type: 'fastp', status: 'muted' } },
      warnings: [{ node_id: 'trim', cause: 'muted', empty_outputs: ['reads'], skipped_nodes: ['align', 'sort'] }],
    } } });
    await renderDetail({ ...failedRun, status: 'completed' });
    expect(screen.getByRole('list', { name: 'Mute and bypass warnings' }).textContent)
      .toBe('Fastp is muted, so reads carried nothing. Skipped because of it: BWA-MEM, Samtools Sort.');
  });

  it('names what a report was made without, also one inside a subgraph', async () => {
    const without = "Made without the result of 't3' (Sample 3) for input 'tables': muted.";
    apiMocks.apiGet.mockResolvedValue({ result: { metadata: {
      nodes: { trim: { type: 'fastp', status: 'completed' }, align: { type: 'bwa_mem', status: 'completed' } },
      links_without_a_value: [{ node_id: 'trim', message: without }],
      subgraph_notes: [
        { subgraph_path: 'align', host: 'align', node_id: 'report', level: 'warn', message: 'The inner one.', missing: true },
        { subgraph_path: 'align', host: 'align', node_id: 'x', level: 'info', message: 'Bypassed x' },
      ],
    } } });
    await renderDetail({ ...failedRun, status: 'completed' });
    const rows = within(screen.getByRole('list', { name: 'Steps that ran without a result' })).getAllByRole('listitem');
    expect(rows.map(row => row.textContent)).toEqual([`Fastp: ${without}`, 'BWA-MEM: The inner one.']);
  });

  it('asks for nothing for a cloud run and offers Retry when the stored run cannot be read', async () => {
    await renderDetail({ ...failedRun, options: { cloud: true } }, false);
    expect(apiMocks.apiGet).not.toHaveBeenCalled();

    apiMocks.apiGet.mockRejectedValueOnce(new Error('offline'));
    await renderDetail({ ...failedRun, run_id: 'run-8' });
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load the details of this run.');
    await act(async () => { fireEvent.click(within(screen.getByRole('alert')).getByRole('button', { name: 'Retry' })); });
    expect(apiMocks.apiGet).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  // The row reads the same answer, so it needs no request of its own afterwards.
  it('puts what Retry read into the answer the row shares', async () => {
    apiMocks.apiGet.mockRejectedValueOnce(new Error('offline'));
    const failed = { ...failedRun, run_id: 'run-9' };
    await renderDetail(failed);
    expect(hasLoadedRunDetail(failed)).toBe(false);

    apiMocks.apiGet.mockResolvedValue({ result: { metadata: { nodes: {} } } });
    await act(async () => { fireEvent.click(within(screen.getByRole('alert')).getByRole('button', { name: 'Retry' })); });

    expect(hasLoadedRunDetail(failed)).toBe(true);
  });
});

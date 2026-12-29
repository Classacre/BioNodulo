import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { Provider } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import RunRow, { type RunRowActions } from '../components/layout/runs/RunRow';
import { clearRunDetailCache, retryRunDetail } from '../features/runs/runDetail';
import type { ObjectInfo, RunRecord } from '../types';

const apiMocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...await importOriginal<typeof import('../api/client')>(), ...apiMocks }));

function run(status: RunRecord['status'], partial: Partial<RunRecord> = {}): RunRecord {
  return {
    run_id: `run-${status}`, status, workflow_name: 'Variant calling', node_statuses: [], node_outputs: {},
    execution_plan: [], previews: {}, artifacts: {}, ...partial,
  };
}

const catalog = { samtools_sort: { display_name: 'Samtools Sort' } } as unknown as ObjectInfo;

function renderRow(record: RunRecord, actions: RunRowActions = {}, outputFolder = true) {
  const onToggle = vi.fn();
  const view = render(
    <Provider>
      <RunRow run={record} expanded={false} onToggle={onToggle} actions={actions} objectInfo={catalog}
        outputFolder={outputFolder} t={i18n.t} locale="en" />
    </Provider>,
  );
  return { ...view, onToggle };
}

beforeEach(async () => {
  await setLanguage('en');
  clearRunDetailCache();
  apiMocks.apiGet.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('RunRow', () => {
  it('names the failed node and the first line of its reason without opening the run', () => {
    renderRow(run('error', {
      execution_plan: ['samtools_sort_0a1b2c3d'],
      node_statuses: [{
        node_id: 'samtools_sort_0a1b2c3d', status: 'error', type: 'samtools_sort',
        error: 'Execution failed for samtools_sort_0a1b2c3d: [bam_sort] truncated file.\nTraceback ...',
      }],
    }));
    expect(screen.getByText('Samtools Sort: [bam_sort] truncated file.')).toHaveClass('run-row-failure');
    expect(screen.queryByText(/Execution failed for/)).not.toBeInTheDocument();
  });

  it('names the failed node alone when it left no reason, without a dangling colon', () => {
    renderRow(run('error', {
      execution_plan: ['samtools_sort_0a1b2c3d'],
      node_statuses: [{ node_id: 'samtools_sort_0a1b2c3d', status: 'error', type: 'samtools_sort' }],
    }));
    expect(document.querySelector('.run-row-failure')).toHaveTextContent(/^Samtools Sort$/);
  });

  it('names the failed node as the run detail does, from the workflow the run was submitted with', async () => {
    const failed = run('error', {
      execution_plan: ['input_0a1b2c3d'],
      node_statuses: [{ node_id: 'input_0a1b2c3d', status: 'error', type: 'input_file', error: 'No such file' }],
    });
    // An open tab holds another node under the same id.
    const names = new Map([['input_0a1b2c3d', { title: 'Input File', type: 'input_file' }]]);
    apiMocks.apiGet.mockResolvedValue({ workflow: { nodes: [{ id: 'input_0a1b2c3d', type: 'sample_sheet', ui: { title: 'Sample sheet' } }] } });
    const onToggle = vi.fn();
    const row = (expanded: boolean) => (
      <Provider>
        <RunRow run={failed} expanded={expanded} onToggle={onToggle} actions={{}} names={names} objectInfo={catalog}
          outputFolder t={i18n.t} locale="en" />
      </Provider>
    );
    const view = render(row(false));
    // Nothing is fetched for a row nobody opened: it names the node from the open tabs.
    expect(document.querySelector('.run-row-failure')).toHaveTextContent('Input File: No such file');
    expect(apiMocks.apiGet).not.toHaveBeenCalled();

    view.rerender(row(true));
    await vi.waitFor(() => expect(view.container.querySelector('.run-row-failure')).toHaveTextContent('Sample sheet: No such file'));
    // Closed again, it keeps the name the detail gave, with no second request.
    view.rerender(row(false));
    await vi.waitFor(() => expect(view.container.querySelector('.run-row-failure')).toHaveTextContent('Sample sheet: No such file'));
    expect(apiMocks.apiGet).toHaveBeenCalledOnce();
  });

  // The row and the opened detail share one answer, so Retry inside the detail
  // makes the row ask again instead of waiting for the run to be opened anew.
  it('asks again when the shared answer is thrown away', async () => {
    const failed = run('error', {
      execution_plan: ['input_0a1b2c3d'],
      node_statuses: [{ node_id: 'input_0a1b2c3d', status: 'error', type: 'input_file', error: 'No such file' }],
    });
    apiMocks.apiGet.mockRejectedValueOnce(new Error('offline'));
    const view = render(
      <Provider>
        <RunRow run={failed} expanded onToggle={vi.fn()} actions={{}} objectInfo={catalog} outputFolder t={i18n.t} locale="en" />
      </Provider>,
    );
    await vi.waitFor(() => expect(apiMocks.apiGet).toHaveBeenCalledOnce());

    apiMocks.apiGet.mockResolvedValue({ workflow: { nodes: [{ id: 'input_0a1b2c3d', type: 'sample_sheet', ui: { title: 'Sample sheet' } }] } });
    await act(async () => { retryRunDetail(failed.run_id); });

    await vi.waitFor(() => expect(view.container.querySelector('.run-row-failure')).toHaveTextContent('Sample sheet: No such file'));
    expect(apiMocks.apiGet).toHaveBeenCalledTimes(2);
  });

  it('shows the run error when no node failed', () => {
    renderRow(run('error', { error: 'The workflow could not be resolved.\nmore' }));
    expect(screen.getByText('The workflow could not be resolved.')).toHaveClass('run-row-failure');
  });

  it('is a button that opens its detail and says whether it is open', () => {
    const { onToggle, container } = renderRow(run('completed'));
    const toggle = container.querySelector<HTMLButtonElement>('.run-row-toggle')!;
    expect(toggle.tagName).toBe('BUTTON');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(onToggle).toHaveBeenCalledWith('run-completed');
    expect(within(toggle).getByRole('img', { name: 'Finished' })).toBeInTheDocument();
  });

  it.each([
    ['error', 'Retry'],
    ['cancelled', 'Retry'],
    ['running', 'Stop'],
    ['pending', 'Cancel'],
  ] as const)('offers one primary action for a %s run: %s', (status, label) => {
    const actions = { onRetryRun: vi.fn(), onCancelRun: vi.fn() };
    renderRow(run(status), actions);
    fireEvent.click(screen.getByRole('button', { name: label }));
    const handler = label === 'Retry' ? actions.onRetryRun : actions.onCancelRun;
    expect(handler).toHaveBeenCalledWith(expect.objectContaining({ run_id: `run-${status}` }));
  });

  it('offers no primary action for a finished run, and Run again in its menu', () => {
    const actions = { onRetryRun: vi.fn(), onCancelRun: vi.fn() };
    renderRow(run('completed'), actions);
    expect(screen.queryByRole('button', { name: /^(Retry|Stop|Cancel)$/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'More actions for Variant calling' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Run again' }));
    expect(actions.onRetryRun).toHaveBeenCalledOnce();
  });

  it('keeps the other actions in its menu, each calling its handler', async () => {
    const actions = {
      onLoadRunWorkflow: vi.fn(), onCompareRun: vi.fn(), onDeleteHistoryEntry: vi.fn(), onRetryRun: vi.fn(),
    };
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    apiMocks.apiGet.mockResolvedValue({ run_id: 'run-error', run_dir: 'D:/work/runs/run-error' });
    renderRow(run('error'), actions);
    const more = () => fireEvent.click(screen.getByRole('button', { name: 'More actions for Variant calling' }));

    more();
    expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual([
      'Open this workflow in a new tab', 'Compare with another run', 'Copy output folder path', 'Copy run ID', 'Delete run',
    ]);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Open this workflow in a new tab' }));
    expect(actions.onLoadRunWorkflow).toHaveBeenCalledOnce();
    more();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Compare with another run' }));
    expect(actions.onCompareRun).toHaveBeenCalledOnce();
    more();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete run' }));
    expect(actions.onDeleteHistoryEntry).toHaveBeenCalledOnce();
    more();
    await act(async () => { fireEvent.click(screen.getByRole('menuitem', { name: 'Copy output folder path' })); });
    expect(apiMocks.apiGet).toHaveBeenCalledWith('/api/runs/run-error');
    expect(writeText).toHaveBeenCalledWith('D:/work/runs/run-error');
  });

  it('leaves out what a cloud run or the hosted editor cannot do', () => {
    renderRow(run('error', { options: { cloud: true } }), {
      onLoadRunWorkflow: vi.fn(), onCompareRun: vi.fn(), onDeleteHistoryEntry: vi.fn(), onRetryRun: vi.fn(),
    }, false);
    expect(screen.getByRole('button', { name: 'Open workflow' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'More actions for Variant calling' }));
    expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual(['Copy run ID']);
  });

  it('reads a run cancelled while it waited as cancelled, with no running time', () => {
    renderRow(run('cancelled', { execution_plan: ['a'], end_time: new Date().toISOString() }));
    expect(screen.getByRole('img', { name: 'Cancelled' })).toBeInTheDocument();
    expect(screen.queryByText(/in progress/i)).not.toBeInTheDocument();
  });
});

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { Provider, createStore, getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../i18n';
import BottomConsole from '../components/layout/BottomConsole';
import { clearRunDetailCache, showRunLog } from '../features/runs/runDetail';
import { logsAtom } from '../state/logs';
import { runsAtom } from '../state/runs';
import type { LogEntry, ObjectInfo, RunRecord } from '../types';
import { formatClock } from '../utils/runTime';

const apiMocks = vi.hoisted(() => ({ apiGet: vi.fn(), apiGetText: vi.fn() }));
vi.mock('../api/client', () => apiMocks);

const catalog = { string_primitive: { display_name: 'String' }, debug: { display_name: 'Debug' } } as unknown as ObjectInfo;

function run(run_id: string, start_time: string, partial: Partial<RunRecord> = {}): RunRecord {
  return {
    run_id, start_time, end_time: start_time, status: 'completed', workflow_name: `Workflow ${run_id}`,
    node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {}, ...partial,
  };
}

function line(run_id: string, node_id: string, message: string, level: LogEntry['level'] = 'info'): LogEntry {
  return { run_id, node_id, level, message, timestamp: '2026-11-24T07:00:00.000Z' };
}

const today = (hours: number, minutes: number) => {
  const date = new Date();
  date.setHours(hours, minutes, 0, 0);
  return date.toISOString();
};

const older = run('run-old', today(7, 1));
const newer = run('run-new', today(7, 8), {
  status: 'error',
  node_statuses: [{ node_id: 'string_primitive_1794274620191', status: 'error', type: 'string_primitive' }],
});

function groups(container: HTMLElement): HTMLElement[] {
  return [...container.querySelectorAll<HTMLElement>('.console-log-group')];
}

function renderConsole(store = getDefaultStore()) {
  return render(<Provider store={store}><BottomConsole objectInfo={catalog} onClose={() => undefined} /></Provider>);
}

beforeEach(async () => {
  await setLanguage('en');
  clearRunDetailCache();
  apiMocks.apiGet.mockReset();
  apiMocks.apiGet.mockImplementation((path: string) => Promise.resolve({ run_dir: `D:/work/runs/${path.split('/').pop()}` }));
  apiMocks.apiGetText.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('console run order', () => {
  it('puts the newest run first and open, titled with its workflow and local time, and names nodes by their display names', async () => {
    const store = createStore();
    store.set(runsAtom, [newer, older]);
    // History lines of the older run arrive after the newer run's live lines.
    store.set(logsAtom, [
      line('run-new', 'string_primitive_1794274620191', 'Node failed: value is empty', 'error'),
      line('run-old', 'debug_0a1b2c3d', 'printed'),
    ]);
    const { container } = renderConsole(store);
    const [first, second] = groups(container);
    expect(first.dataset.runId).toBe('run-new');
    expect(second.dataset.runId).toBe('run-old');

    const firstToggle = within(first).getByRole('button', { expanded: true });
    expect(firstToggle).toHaveAttribute('title', 'run-new');
    expect(first.querySelector('.console-log-group-title')?.textContent).toBe(`Workflow run-new · ${formatClock(newer.start_time, 'en')}`);
    expect(within(first).getByRole('img', { name: 'Failed' })).toBeInTheDocument();
    expect(within(second).getByRole('button', { expanded: false })).toBeInTheDocument();

    expect(first.querySelector('.console-log-node-title')?.textContent).toBe('String');
    expect(screen.queryByText('string_primitive_1794274620191')).not.toBeInTheDocument();
    expect(screen.getByText('Node failed: value is empty').closest('.console-log-line')).toHaveClass('error');

    fireEvent.click(within(second).getByRole('button', { expanded: false }));
    expect(second.querySelector('.console-log-node-title')?.textContent).toBe('Debug');
    await act(async () => { await Promise.resolve(); });
  });

  it('opens a run that starts while it is open and closes the previous newest one, unless the user opened it', async () => {
    const store = createStore();
    store.set(runsAtom, [older]);
    store.set(logsAtom, [line('run-old', 'a', 'old line')]);
    const { container } = renderConsole(store);
    expect(screen.getByText('old line')).toBeInTheDocument();

    act(() => {
      store.set(runsAtom, [newer, older]);
      store.set(logsAtom, [line('run-old', 'a', 'old line'), line('run-new', 'b', 'new line')]);
    });
    expect(groups(container)[0].dataset.runId).toBe('run-new');
    expect(screen.getByText('new line')).toBeInTheDocument();
    expect(screen.queryByText('old line')).not.toBeInTheDocument();

    // A group the user opened stays open when a newer run arrives.
    fireEvent.click(within(groups(container)[1]).getByRole('button', { expanded: false }));
    const third = run('run-third', today(7, 20), { status: 'running' });
    act(() => {
      store.set(runsAtom, [third, newer, older]);
      store.set(logsAtom, [line('run-old', 'a', 'old line'), line('run-new', 'b', 'new line'), line('run-third', 'c', 'third line')]);
    });
    expect(groups(container).map(group => group.dataset.runId)).toEqual(['run-third', 'run-new', 'run-old']);
    expect(screen.getByText('third line')).toBeInTheDocument();
    expect(screen.getByText('old line')).toBeInTheDocument();
    expect(screen.queryByText('new line')).not.toBeInTheDocument();
    await act(async () => { await Promise.resolve(); });
  });

  it('copies a run id from its group', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const store = createStore();
    store.set(runsAtom, [older]);
    store.set(logsAtom, [line('run-old', 'a', 'old line')]);
    renderConsole(store);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Copy run ID' })); });
    expect(writeText).toHaveBeenCalledWith('run-old');
  });
});

describe('console header', () => {
  it('names the Outputs tab and shows where the selected run put its outputs, with Copy', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const store = createStore();
    store.set(runsAtom, [newer, older]);
    store.set(logsAtom, [line('run-new', 'b', 'new line'), line('run-old', 'a', 'old line')]);
    const { container } = renderConsole(store);
    expect(screen.getByRole('button', { name: 'Outputs' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Previews/ })).not.toBeInTheDocument();
    const outputs = await screen.findByRole('group', { name: 'Output folder of the selected run' });
    expect(within(outputs).getByTitle('D:/work/runs/run-new')).toHaveTextContent('D:/work/runs/run-new');
    await act(async () => { fireEvent.click(within(outputs).getByRole('button', { name: 'Copy output folder path' })); });
    expect(writeText).toHaveBeenCalledWith('D:/work/runs/run-new');

    // Clicking another run selects it.
    fireEvent.click(within(groups(container)[1]).getByRole('button', { expanded: false }));
    await waitFor(() => expect(within(screen.getByRole('group', { name: 'Output folder of the selected run' })).getByTitle('D:/work/runs/run-old')).toBeInTheDocument());
    expect(container.querySelector('.bottom-console > .console-tabs')?.nextElementSibling).toHaveClass('console-body');
  });

  it('shows no output folder in the hosted editor', async () => {
    const store = createStore();
    store.set(runsAtom, [newer]);
    render(<Provider store={store}><BottomConsole editorMode onClose={() => undefined} /></Provider>);
    await act(async () => { await Promise.resolve(); });
    expect(screen.queryByRole('group', { name: 'Output folder of the selected run' })).not.toBeInTheDocument();
    expect(apiMocks.apiGet).not.toHaveBeenCalled();
  });

  it('shows the report error with a Retry that asks again', async () => {
    apiMocks.apiGetText.mockRejectedValueOnce(new Error('500')).mockResolvedValueOnce('<p>report</p>');
    const store = createStore();
    store.set(runsAtom, [newer]);
    renderConsole(store);
    fireEvent.click(screen.getByRole('button', { name: 'Report' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Could not load the provenance report');
    fireEvent.click(within(alert).getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(screen.getByTitle('Run report')).toBeInTheDocument());
    expect(apiMocks.apiGetText).toHaveBeenCalledTimes(2);
  });

  it('opens on the node View log asked for', async () => {
    const store = getDefaultStore();
    store.set(runsAtom, [newer, older]);
    store.set(logsAtom, [line('run-new', 'b', 'new line'), line('run-old', 'a', 'old line'), line('run-old', 'z', 'other node line')]);
    const scrolled = vi.fn();
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scrolled;
    try {
      act(() => showRunLog('run-old', 'a'));
      renderConsole(store);
      expect(screen.getByText('old line')).toBeInTheDocument();
      expect(scrolled).toHaveBeenCalled();
      expect((scrolled.mock.contexts[0] as HTMLElement).dataset.logNode).toBe('run-old:a');
      await act(async () => { await Promise.resolve(); });
    } finally {
      Element.prototype.scrollIntoView = original;
      store.set(runsAtom, []);
      store.set(logsAtom, []);
    }
  });
});

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import BottomConsole from '../components/layout/BottomConsole';
import RunsDrawer from '../components/layout/RunsDrawer';
import { ensureRunLog, loadRunLog, STORED_LOG_LINES, storedLogStatesAtom } from '../features/runs/runLogs';
import { openRunIdAtom, showRunInPanel, showRunLog } from '../features/runs/runDetail';
import { setLanguage } from '../i18n';
import { flushLogs, logsAtom, MAX_LOGS, setLogs, storedLogRunsAtom } from '../state/logs';
import { setRuns } from '../state/runs';
import type { LogEntry, RunRecord } from '../types';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...await importOriginal<typeof import('../api/client')>(), apiGet: mocks.apiGet }));

const store = getDefaultStore();
const run = (run_id: string, patch: Partial<RunRecord> = {}): RunRecord => ({
  run_id, workflow_name: `Calc ${run_id}`, status: 'completed', node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {},
  start_time: '2026-11-20T10:00:00Z', end_time: '2026-11-20T10:01:00Z', ...patch,
});
const live = (message: string, run_id = 'other'): LogEntry => ({ run_id, node_id: 'n', level: 'info', message, timestamp: '2026-11-20T11:00:00Z' });
const stored = (count: number, prefix = 'line') => Array.from({ length: count }, (_, index) => ({ node_id: 'n', stream: 'stdout', message: `${prefix} ${index}`, timestamp: '2026-11-20T10:00:30Z' }));
const logPaths = () => mocks.apiGet.mock.calls.map(([path]) => path as string).filter(path => path.includes('/logs'));
const messages = () => { flushLogs(); return store.get(logsAtom).map(line => line.message); };
const state = (runId: string) => store.get(storedLogStatesAtom).get(runId);

function answer(logs: Record<string, unknown>) {
  mocks.apiGet.mockImplementation(async (path: string) => {
    const key = Object.keys(logs).find(candidate => path.startsWith(candidate));
    if (!key) return {};
    if (logs[key] instanceof Error) throw logs[key];
    return logs[key];
  });
}

beforeEach(async () => {
  await setLanguage('en');
  mocks.apiGet.mockReset();
  store.set(storedLogStatesAtom, new Map());
  store.set(storedLogRunsAtom, []);
  store.set(openRunIdAtom, null);
  setLogs([]);
  setRuns([run('r1')]);
});
afterEach(() => { setRuns([]); setLogs([]); });

describe('reading a stored log', () => {
  it('takes the place of the lines the buffer has of the run, and of no others', async () => {
    setLogs([live('live', 'r1'), live('kept')]);
    answer({ '/api/runs/r1/logs': { finished_at: 'x', logs: stored(2) } });
    await loadRunLog('r1');
    expect(messages()).toEqual(['line 0', 'line 1', 'kept']);
    expect(state('r1')).toBe('whole');
  });

  it('says when an output file has earlier lines than the end that was asked for', async () => {
    answer({ '/api/runs/r1/logs': { finished_at: 'x', logs: stored(200) } });
    await loadRunLog('r1', 200);
    expect(state('r1')).toBe('part');
  });

  it('reads the last page of a log longer than one answer, and leaves room for the other runs', async () => {
    setLogs(Array.from({ length: MAX_LOGS }, (_, index) => live(`live ${index}`)));
    answer({
      [`/api/runs/r1/logs?tail=${STORED_LOG_LINES}&offset=3000`]: { finished_at: 'x', logs: stored(5000, 'end') },
      '/api/runs/r1/logs': { finished_at: 'x', has_more: true, total: 8000, limit: 5000, logs: stored(5000, 'start') },
    });
    await loadRunLog('r1');
    const lines = messages();
    expect(lines).toHaveLength(MAX_LOGS);
    expect(lines[STORED_LOG_LINES - 1]).toBe('end 4999');
    expect(lines.at(-1)).toBe(`live ${MAX_LOGS - 1}`);
  });

  it('does not touch a run that is still going, nor a cloud run', async () => {
    setRuns([run('r1', { status: 'running' }), run('cloud', { options: { cloud: true } })]);
    await loadRunLog('r1');
    await loadRunLog('cloud');
    expect(mocks.apiGet).not.toHaveBeenCalled();
  });

  it('reads nothing again for a run whose lines are there', async () => {
    setLogs([live('live', 'r1')]);
    ensureRunLog('r1');
    expect(mocks.apiGet).not.toHaveBeenCalled();
  });

  it('tells a run that left no log from one whose log could not be read', async () => {
    answer({ '/api/runs/r1/logs': new ApiError('gone', 404, 'Not Found', null) });
    await loadRunLog('r1');
    expect(state('r1')).toBe('none');
    answer({ '/api/runs/r1/logs': new ApiError('down', 500, 'Error', null) });
    await loadRunLog('r1');
    expect(state('r1')).toBe('failed');
  });
});

describe('the console', () => {
  const groups = () => screen.getAllByRole('button', { name: /Calc/ });

  it('offers the runs from before the page was loaded and reads a log when its group is opened', async () => {
    setRuns([run('r1'), run('r0', { start_time: '2026-11-19T10:00:00Z' })]);
    store.set(storedLogRunsAtom, ['r1', 'r0']);
    setLogs([live('newest', 'r1')]);
    answer({ '/api/runs/r0/logs': { finished_at: 'x', logs: [{ node_id: 'engine', level: 'warn', message: 'old warning', stream: 'event', timestamp: '2026-11-19T10:00:00Z' }] } });
    render(<BottomConsole onClose={vi.fn()} />);
    expect(groups()).toHaveLength(2);
    expect(logPaths()).toEqual([]);
    fireEvent.click(groups()[1]);
    await waitFor(() => { flushLogs(); expect(document.querySelector('[data-run-id="r0"] .console-log-node-title')).not.toBeNull(); });
    expect(logPaths()).toEqual([`/api/runs/r0/logs?tail=${STORED_LOG_LINES}`]);
  });

  it('says that a log could not be read and reads it again when asked', async () => {
    store.set(storedLogRunsAtom, ['r1']);
    answer({ '/api/runs/r1/logs': new ApiError('down', 500, 'Error', null) });
    render(<BottomConsole onClose={vi.fn()} />);
    const again = await screen.findByRole('button', { name: 'Try again' });
    expect(screen.getByText('The log could not be read.')).toBeInTheDocument();
    answer({ '/api/runs/r1/logs': { finished_at: 'x', logs: stored(1) } });
    fireEvent.click(again);
    await waitFor(() => expect(messages()).toEqual(['line 0']));
    expect(screen.queryByText('The log could not be read.')).toBeNull();
  });

  it('loads the earlier lines of a log of which only the end was read', async () => {
    answer({ '/api/runs/r1/logs': { finished_at: 'x', logs: stored(200) } });
    await loadRunLog('r1', 200);
    render(<BottomConsole onClose={vi.fn()} />);
    answer({ '/api/runs/r1/logs': { finished_at: 'x', logs: stored(900) } });
    fireEvent.click(screen.getByRole('button', { name: 'Load earlier lines' }));
    await waitFor(() => expect(messages()).toHaveLength(900));
    expect(screen.queryByRole('button', { name: 'Load earlier lines' })).toBeNull();
  });

  it('reads the log of a run that View log asks for, also after the console was cleared', async () => {
    answer({ '/api/runs/r1/logs': { finished_at: 'x', logs: stored(1) } });
    render(<BottomConsole onClose={vi.fn()} />);
    for (let time = 0; time < 2; time += 1) {
      act(() => { setLogs([]); showRunLog('r1', 'n'); });
      await waitFor(() => expect(messages()).toEqual(['line 0']));
    }
    expect(logPaths()).toHaveLength(2);
  });
});

describe('the Runs panel', () => {
  it('opens at the run something else points at, past a filter', async () => {
    setRuns([run('r1'), run('r0', { status: 'error' })]);
    answer({});
    render(<RunsDrawer open onClose={vi.fn()} />);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nothing like it' } });
    expect(screen.queryByText('Calc r0')).toBeNull();
    act(() => showRunInPanel('r0'));
    await waitFor(() => expect(document.querySelector('[aria-expanded="true"][aria-controls="run-detail-r0"]')).not.toBeNull());
  });

  describe('asked for a run that is open already', () => {
    const openRow = () => document.querySelector('[aria-expanded="true"][aria-controls="run-detail-r0"]');
    const search = () => screen.getByRole<HTMLInputElement>('searchbox');
    const openAtR0 = async () => {
      setRuns([run('r1'), run('r0', { status: 'error' })]);
      answer({});
      const view = render(<RunsDrawer open onClose={vi.fn()} />);
      act(() => showRunInPanel('r0'));
      await waitFor(() => expect(openRow()).not.toBeNull());
      return view;
    };

    it('clears a search that hides it', async () => {
      await openAtR0();
      fireEvent.change(search(), { target: { value: 'nothing like it' } });
      expect(openRow()).toBeNull();
      act(() => showRunInPanel('r0'));
      expect(openRow()).not.toBeNull();
      expect(search().value).toBe('');
    });

    it('clears a status filter that hides it', async () => {
      await openAtR0();
      fireEvent.click(screen.getByRole('radio', { name: /^Finished/ }));
      expect(openRow()).toBeNull();
      act(() => showRunInPanel('r0'));
      expect(openRow()).not.toBeNull();
      expect(screen.getByRole('radio', { name: /^All/ })).toBeChecked();
    });

    it('unfolds its date section', async () => {
      await openAtR0();
      fireEvent.click(document.querySelector('.history-bucket-header')!);
      expect(openRow()).toBeNull();
      act(() => showRunInPanel('r0'));
      expect(openRow()).not.toBeNull();
    });

    it('scrolls to it again when it is visible', async () => {
      await openAtR0();
      const scrollIntoView = vi.fn();
      openRow()!.closest<HTMLElement>('.run-row')!.scrollIntoView = scrollIntoView;
      act(() => showRunInPanel('r0'));
      expect(scrollIntoView).toHaveBeenCalledOnce();
    });

    it('keeps the filter when a row is folded and unfolded by hand', async () => {
      await openAtR0();
      fireEvent.change(search(), { target: { value: 'r1' } });
      const toggle = () => document.querySelector<HTMLButtonElement>('.run-row-toggle')!;
      for (const expanded of ['true', 'false', 'true']) {
        fireEvent.click(toggle());
        expect(toggle()).toHaveAttribute('aria-expanded', expanded);
        expect(search().value).toBe('r1');
      }
    });
  });

  it('shows a run that is asked for before it is listed as soon as it is', async () => {
    answer({});
    render(<RunsDrawer open onClose={vi.fn()} />);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nothing like it' } });
    act(() => showRunInPanel('late'));
    expect(screen.getByRole<HTMLInputElement>('searchbox').value).toBe('nothing like it');
    act(() => setRuns(previous => [run('late'), ...previous]));
    await waitFor(() => expect(document.querySelector('[aria-expanded="true"][aria-controls="run-detail-late"]')).not.toBeNull());
    expect(screen.getByRole<HTMLInputElement>('searchbox').value).toBe('');
  });

  it('does not repeat an earlier request when it is opened again', async () => {
    answer({});
    const view = render(<RunsDrawer open onClose={vi.fn()} />);
    act(() => showRunInPanel('r1'));
    await waitFor(() => expect(document.querySelector('[aria-controls="run-detail-r1"]')).not.toBeNull());
    view.rerender(<RunsDrawer open={false} onClose={vi.fn()} />);
    view.rerender(<RunsDrawer open onClose={vi.fn()} />);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nothing like it' } });
    act(() => setRuns(previous => [run('new'), ...previous]));
    expect(screen.getByRole<HTMLInputElement>('searchbox').value).toBe('nothing like it');
  });

  it('lists the waiting runs in the order they start', () => {
    setRuns([run('third', { status: 'pending' }), run('second', { status: 'pending' }), run('first', { status: 'running' })]);
    answer({});
    render(<RunsDrawer open onClose={vi.fn()} onMoveRun={vi.fn()} />);
    expect(screen.getAllByText(/^Calc /).map(item => item.textContent)).toEqual(['Calc first', 'Calc second', 'Calc third']);
    expect(screen.getAllByRole('button', { name: 'Move earlier' }).map(button => (button as HTMLButtonElement).disabled)).toEqual([true, false]);
  });
});

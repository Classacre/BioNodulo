import { renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CONSOLE_START_RUNS, useRunQueueBootstrap } from '../features/runs/useRunQueueBootstrap';
import { setLanguage } from '../i18n';
import { flushLogs, logsAtom, setLogs, storedLogRunsAtom } from '../state/logs';
import { getRuns, setRuns } from '../state/runs';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: mocks.apiGet,
}));

const store = getDefaultStore();
const record = (run_id: string, status: string, patch: Record<string, unknown> = {}) => ({
  run_id, status, node_statuses: [], execution_plan: [], previews: {}, artifacts: {}, ...patch,
});

function respond(routes: Record<string, unknown>) {
  mocks.apiGet.mockImplementation(async (path: string) => {
    if (!(path in routes)) throw new Error(`unexpected ${path}`);
    const value = routes[path];
    if (value instanceof Error) throw value;
    return value;
  });
}

const paths = () => mocks.apiGet.mock.calls.map(([path]) => path as string);

beforeEach(async () => {
  await setLanguage('en');
  mocks.apiGet.mockReset();
});

afterEach(() => {
  setRuns([]);
  setLogs([]);
  store.set(storedLogRunsAtom, []);
});

describe('the finished runs of the local engine at start', () => {
  it('are listed after what a snapshot put there, and only the end of the newest log is read', async () => {
    setRuns([{ run_id: 'active', status: 'running', workflow_name: 'Calc', node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {} }]);
    respond({
      '/api/history': { history: [
        record('waited', 'cancelled', { started_at: null, finished_at: 1_763_632_900 }),
        record('done', 'completed', { workflow_name: 'Calc', started_at: 1_763_632_800 }),
        record('older', 'completed', { started_at: 1_763_632_700 }),
      ] },
      '/api/runs/done/logs?tail=200': { finished_at: 'x', logs: [{ message: 'finished' }, { node_id: 'math', level: 'warn', message: 'slow disk', timestamp: '2026-11-20T10:00:00Z' }] },
    });

    const view = renderHook(() => useRunQueueBootstrap(true));

    await waitFor(() => { flushLogs(); expect(store.get(logsAtom)).toHaveLength(2); });
    // The queue comes with the socket's snapshot; a run that never started has no log to ask for.
    expect(paths()).toEqual(['/api/history', '/api/runs/done/logs?tail=200']);
    expect(getRuns().map(run => [run.run_id, run.status, run.workflow_name])).toEqual([
      ['active', 'running', 'Calc'], ['waited', 'cancelled', 'Untitled workflow'], ['done', 'completed', 'Calc'], ['older', 'completed', 'Untitled workflow'],
    ]);
    expect(store.get(logsAtom)).toEqual([
      expect.objectContaining({ run_id: 'done', node_id: 'engine', level: 'info', message: 'finished' }),
      expect.objectContaining({ run_id: 'done', node_id: 'math', level: 'warn', message: 'slow disk' }),
    ]);
    // The console offers the others, to be read when they are opened.
    expect(store.get(storedLogRunsAtom)).toEqual(['done', 'older']);
    view.unmount();
  });

  it(`offers the logs of the ${CONSOLE_START_RUNS} newest runs only`, async () => {
    const history = Array.from({ length: CONSOLE_START_RUNS + 5 }, (_, index) => record(`run-${index}`, 'completed', { started_at: 1_763_632_800 - index }));
    respond({ '/api/history': { history }, '/api/runs/run-0/logs?tail=200': { logs: [] } });
    const view = renderHook(() => useRunQueueBootstrap(true));
    await waitFor(() => expect(getRuns()).toHaveLength(CONSOLE_START_RUNS + 5));
    expect(store.get(storedLogRunsAtom)).toHaveLength(CONSOLE_START_RUNS);
    await waitFor(() => expect(paths()).toHaveLength(2));
    view.unmount();
  });

  it('keep what could be read when a payload is unusable', async () => {
    respond({
      '/api/history': { history: [record('done', 'completed', { started_at: 1 }), { status: 'completed' }] },
      '/api/runs/done/logs?tail=200': new Error('gone'),
    });
    const view = renderHook(() => useRunQueueBootstrap(true));
    await waitFor(() => expect(getRuns().map(run => run.run_id)).toEqual(['done']));
    view.unmount();
  });

  it('asks nothing where there is no local engine', async () => {
    const view = renderHook(() => useRunQueueBootstrap(false));
    await Promise.resolve();
    expect(mocks.apiGet).not.toHaveBeenCalled();
    view.unmount();
  });
});

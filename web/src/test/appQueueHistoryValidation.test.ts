import { renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BOOTSTRAP_LOG_RUNS, useRunQueueBootstrap } from '../features/runs/useRunQueueBootstrap';
import { setLanguage } from '../i18n';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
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
});

describe('the local engine\'s queue and history at start', () => {
  it('lists the queue first, then the history, and reads the log lines of the newest runs', async () => {
    respond({
      '/api/queue': { pending: [record('waiting', 'pending', { workflow_id: 'wf-open' })], running: [record('active', 'running')] },
      '/api/history': { history: [record('active', 'completed'), record('done', 'completed', { workflow_name: 'Calc' })] },
      '/api/runs/waiting/logs': { logs: [] },
      '/api/runs/active/logs': { logs: [{ node_id: 'math', level: 'warn', message: 'slow disk', timestamp: '2026-11-20T10:00:00Z' }] },
      '/api/runs/done/logs': { logs: [{ message: 'finished' }] },
    });

    const view = renderHook(() => useRunQueueBootstrap(true));

    await waitFor(() => expect(paths()).toHaveLength(5));
    expect(paths().slice(0, 2)).toEqual(['/api/queue', '/api/history']);
    expect(getRuns().map(run => [run.run_id, run.status, run.workflow_id, run.workflow_name])).toEqual([
      ['waiting', 'pending', 'wf-open', 'Untitled workflow'],
      ['active', 'running', undefined, 'Untitled workflow'],
      ['done', 'completed', undefined, 'Calc'],
    ]);
    await waitFor(() => { flushLogs(); expect(store.get(logsAtom)).toHaveLength(2); });
    expect(store.get(logsAtom)).toEqual(expect.arrayContaining([
      expect.objectContaining({ run_id: 'active', node_id: 'math', level: 'warn', message: 'slow disk' }),
      expect.objectContaining({ run_id: 'done', node_id: 'engine', level: 'info', message: 'finished' }),
    ]));
    view.unmount();
  });

  it(`reads the log lines of the ${BOOTSTRAP_LOG_RUNS} newest runs only`, async () => {
    const history = Array.from({ length: BOOTSTRAP_LOG_RUNS + 5 }, (_, index) => record(`run-${index}`, 'completed'));
    const routes: Record<string, unknown> = { '/api/queue': { pending: [], running: [] }, '/api/history': { history } };
    for (const run of history) routes[`/api/runs/${run.run_id}/logs`] = { logs: [] };
    respond(routes);

    const view = renderHook(() => useRunQueueBootstrap(true));

    await waitFor(() => expect(getRuns()).toHaveLength(BOOTSTRAP_LOG_RUNS + 5));
    await waitFor(() => expect(paths().filter(path => path.endsWith('/logs'))).toHaveLength(BOOTSTRAP_LOG_RUNS));
    view.unmount();
  });

  it('keeps what it could read when one list or a payload is unusable', async () => {
    respond({
      '/api/queue': new Error('offline'),
      '/api/history': { history: [record('done', 'completed'), { status: 'completed' }] },
      '/api/runs/done/logs': new Error('gone'),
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

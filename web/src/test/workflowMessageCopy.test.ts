import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord } from '../types';

const apiMocks = vi.hoisted(() => ({
  apiGet: vi.fn(),
}));

vi.mock('../api/client', () => apiMocks);

const notificationMocks = vi.hoisted(() => ({
  toast: {
    error: vi.fn(),
  },
  notify: vi.fn(),
  updateNotification: vi.fn(),
  dismissNotification: vi.fn(),
  getNotificationsSnapshot: () => [],
}));

vi.mock('../state/notifications', () => notificationMocks);

const runningRun = {
  run_id: 'run-1',
  status: 'running',
  workflow_name: 'RNA-seq',
  node_statuses: [],
  node_outputs: {},
  execution_plan: [],
  previews: {},
  artifacts: {},
} as RunRecord;

/** Mount the message hook on an injected subscription; returns its handler. */
async function mountMessages(runs: RunRecord[]): Promise<((msg: unknown) => void) | undefined> {
  const { useWorkflowMessages } = await import('../hooks/workflow/useWorkflowMessages');
  const { setRuns } = await import('../state/runs');
  setRuns(runs);
  let handler: ((msg: unknown) => void) | undefined;
  const subscribe = (next: (msg: unknown) => void) => {
    handler = next;
    return () => {
      handler = undefined;
    };
  };
  renderHook(() => useWorkflowMessages(subscribe));
  return handler;
}

async function loggedMessages(): Promise<string[]> {
  const { flushLogs, logsAtom } = await import('../state/logs');
  flushLogs();
  return getDefaultStore().get(logsAtom).map(log => log.message);
}

async function runs(): Promise<RunRecord[]> {
  const { getRuns } = await import('../state/runs');
  return getRuns();
}

describe('Workflow message copy i18n', () => {
  beforeEach(async () => {
    apiMocks.apiGet.mockReset().mockResolvedValue({});
    notificationMocks.toast.error.mockReset();
    notificationMocks.notify.mockReset();
    const { setLogs } = await import('../state/logs');
    setLogs([]);
  });

  it('returns run-failure toast copy from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');

    await setLanguage('es');

    expect(i18n.t('console.actions.runFailedTitle')).toBe('Ejecución fallida');
    expect(i18n.t('console.actions.workflowFallback')).toBe('Flujo de trabajo');
    expect(i18n.t('console.actions.workflowFallback')).not.toBe('Workflow');

    const handler = await mountMessages([{ ...runningRun, run_id: 'run-es' }]);
    // This editor submitted the run, so its failure is announced.
    (await import('../features/runs/runOwnership')).rememberOwnRun('run-es');
    act(() => {
      handler?.({ type: 'node_error', data: { run_id: 'run-es', node_id: 'align', error: 'Execution failed for align: index missing' } });
      handler?.({ type: 'queue_finish', data: { run_id: 'run-es', status: 'failed' } });
    });
    expect(notificationMocks.notify).toHaveBeenLastCalledWith(expect.objectContaining({
      id: 'run:run-es', tone: 'error', title: 'align falló: index missing',
    }));
  });

  it('logs queue errors and interruptions from the active locale', async () => {
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    const handler = await mountMessages([{ ...runningRun, node_statuses: [{ node_id: 'node-1', status: 'running' }] }]);

    expect(handler).toBeDefined();

    act(() => {
      handler?.({
        type: 'queue_error',
        data: {
          run_id: 'run-1',
          error: 'boom',
          timestamp: '2026-06-07T05:00:00.000Z',
        },
      });
      handler?.({
        type: 'queue_interrupt',
        data: {
          run_id: 'run-1',
          timestamp: '2026-06-07T05:00:01.000Z',
        },
      });
    });

    const logs = await loggedMessages();
    expect(logs).toContain('Error de ejecución: boom');
    expect(logs).toContain('Ejecución interrumpida');
    expect(logs).not.toContain('Run error: boom');
    expect(logs).not.toContain('Run interrupted');
    expect((await runs())[0].node_statuses).toEqual([{ node_id: 'node-1', status: 'error', ended_at: '2026-06-07T05:00:00.000Z' }]);
  });

  it('logs workflow lifecycle events from the active locale', async () => {
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    apiMocks.apiGet.mockResolvedValue({});

    const handler = await mountMessages([runningRun]);

    expect(handler).toBeDefined();

    act(() => {
      handler?.({
        type: 'start',
        data: {
          run_id: 'run-1',
          total_nodes: 3,
          timestamp: '2026-06-07T05:00:00.000Z',
        },
      });
      handler?.({
        type: 'node_start',
        data: {
          run_id: 'run-1',
          node_id: 'node-1',
          progress: '1/3',
          node_type: 'CsvReader',
          timestamp: '2026-06-07T05:00:01.000Z',
        },
      });
      handler?.({
        type: 'node_complete',
        data: {
          run_id: 'run-1',
          node_id: 'node-1',
          timestamp: '2026-06-07T05:00:02.000Z',
        },
      });
      handler?.({
        type: 'node_error',
        data: {
          run_id: 'run-1',
          node_id: 'node-2',
          error: 'boom',
          timestamp: '2026-06-07T05:00:03.000Z',
        },
      });
      handler?.({
        type: 'node_skip',
        data: {
          run_id: 'run-1',
          node_id: 'node-3',
          reason: 'upstream failed',
          timestamp: '2026-06-07T05:00:04.000Z',
        },
      });
      handler?.({
        type: 'node_bypass',
        data: {
          run_id: 'run-1',
          node_id: 'node-4',
          timestamp: '2026-06-07T05:00:05.000Z',
        },
      });
      handler?.({
        type: 'node_cache_hit',
        data: {
          run_id: 'run-1',
          node_id: 'node-5',
          timestamp: '2026-06-07T05:00:06.000Z',
        },
      });
      handler?.({
        type: 'complete',
        data: {
          run_id: 'run-1',
          status: 'completed',
          timestamp: '2026-06-07T05:00:07.000Z',
        },
      });
      handler?.({
        type: 'error',
        data: {
          run_id: 'run-1',
          message: 'engine stopped',
          timestamp: '2026-06-07T05:00:08.000Z',
        },
      });
      handler?.({
        type: 'cancelled',
        data: {
          run_id: 'run-1',
          timestamp: '2026-06-07T05:00:09.000Z',
        },
      });
      handler?.({
        type: 'queue_submit',
        data: {
          run_id: 'run-1',
          timestamp: '2026-06-07T05:00:10.000Z',
        },
      });
      handler?.({
        type: 'queue_start',
        data: {
          run_id: 'run-1',
          timestamp: '2026-06-07T05:00:11.000Z',
        },
      });
      handler?.({
        type: 'queue_finish',
        data: {
          run_id: 'run-1',
          status: 'completed',
          timestamp: '2026-06-07T05:00:12.000Z',
        },
      });
    });

    const logs = await loggedMessages();
    expect(logs).toEqual(expect.arrayContaining([
      'Flujo de trabajo iniciado (3 nodos)',
      'Nodo iniciado [1/3] CsvReader',
      'Nodo completado',
      'Error de nodo: boom',
      'Nodo omitido (upstream failed)',
      'Nodo omitido por bypass',
      'Resultado en caché - omitiendo ejecución',
      'Flujo de trabajo completado',
      'Error de flujo de trabajo: engine stopped',
      'Flujo de trabajo cancelado',
      'Ejecución enviada',
      'Ejecución iniciada',
      'Ejecución terminada (completado)',
    ]));
    [
      'Workflow started (3 nodes)',
      'Node start [1/3] CsvReader',
      'Node completed',
      'Node error: boom',
      'Node skipped (upstream failed)',
      'Node bypassed',
      'Cache hit - skipping execution',
      'Workflow completed',
      'Workflow error: engine stopped',
      'Workflow cancelled',
      'Workflow iniciado (3 nodos)',
      'Workflow completado',
      'Error de workflow: engine stopped',
      'Workflow cancelado',
      'Run submitted',
      'Run started',
      'Run finished (completed)',
    ].forEach(message => {
      expect(logs).not.toContain(message);
    });
  });

  it('uses localized fallback copy for node errors without details', async () => {
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    const handler = await mountMessages([runningRun]);

    expect(handler).toBeDefined();

    act(() => {
      handler?.({
        type: 'node_error',
        data: {
          run_id: 'run-1',
          node_id: 'node-2',
          timestamp: '2026-06-07T05:00:03.000Z',
        },
      });
    });

    expect((await runs())[0].node_statuses).toEqual([{ node_id: 'node-2', status: 'error', error: 'Error de nodo', ended_at: '2026-06-07T05:00:03.000Z' }]);
    const logs = await loggedMessages();
    expect(logs).toContain('Error de nodo: Error de nodo');
    expect(logs).not.toContain('Node error: Node error');
  });
});

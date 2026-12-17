import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn(), apiPost: vi.fn(), confirmDialog: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: mocks.apiGet,
  apiPost: mocks.apiPost,
}));
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(),
  confirmDialog: mocks.confirmDialog,
}));

import i18n, { setLanguage } from '../i18n';
import {
  cancelRunQuestion, createClearHistoryHandler, createClearQueueHandler, createLoadRunWorkflowHandler, createRetryRunHandler,
} from '../features/runs/runActions';
import { getRuns, setRuns } from '../state/runs';
import { toast } from '../state/notifications';

function runRecord(partial: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return {
    status: 'pending', workflow_name: '', node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {},
    ...partial,
  };
}

beforeEach(async () => {
  await setLanguage('es');
  mocks.confirmDialog.mockReset().mockResolvedValue(false);
});
afterEach(async () => {
  setRuns([]);
  vi.restoreAllMocks();
  await setLanguage('en');
});

describe('the run actions of the console and the Runs panel, in Spanish', () => {
  it('ask their questions in the language of the editor', async () => {
    expect(cancelRunQuestion(runRecord({ run_id: 'run-1', workflow_name: 'RNA-seq' }))).toMatchObject({
      title: '¿Cancelar ejecución?', message: '¿Cancelar RNA-seq?', confirmLabel: 'Cancelar ejecución', tone: 'danger',
    });
    await createClearQueueHandler({ getRuns: () => [], setRuns: vi.fn() })();
    await createClearHistoryHandler({ setRuns: vi.fn() })();
    expect(mocks.confirmDialog.mock.calls.map(([options]) => options)).toEqual([
      { title: '¿Limpiar cola?', message: '¿Quitar todas las ejecuciones pendientes de la cola?', confirmLabel: 'Limpiar cola', tone: 'warning' },
      {
        title: '¿Limpiar historial?',
        message: '¿Quitar todas las ejecuciones completadas del historial? Esta acción no se puede deshacer.',
        confirmLabel: 'Limpiar historial',
        tone: 'warning',
      },
    ]);
  });

  it('name a retried run and say it is queued', async () => {
    mocks.apiPost.mockResolvedValue({ run_id: 'again' });
    const success = vi.spyOn(toast, 'success');
    await createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() })(runRecord({ run_id: 'run-2', status: 'error' }));

    expect(getRuns()[0].workflow_name).toBe('Flujo de trabajo sin título (reintento)');
    expect(success).toHaveBeenCalledWith('Reintento en cola', { message: 'again' });
  });

  it('name a workflow loaded from a run that had no name, and say so', async () => {
    mocks.apiGet.mockResolvedValue({ workflow: { nodes: [], edges: [] } as unknown as Workflow });
    const success = vi.spyOn(toast, 'success');
    const addWorkflow = vi.fn((workflow: Workflow) => workflow.id ?? 'opened');
    await createLoadRunWorkflowHandler({
      openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn(), addWorkflow, editorMode: false, canvasRef: { current: null },
    })(runRecord({ run_id: 'run-2' }));

    expect(addWorkflow.mock.calls[0][0].name).toBe('Ejecución run-2');
    expect(success).toHaveBeenCalledWith('Flujo de trabajo cargado desde la ejecución', { message: 'Ejecución run-2' });
  });

  it('report a run whose workflow cannot be found', async () => {
    mocks.apiGet.mockResolvedValue({});
    const error = vi.spyOn(toast, 'error');
    await createLoadRunWorkflowHandler({
      openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn(), addWorkflow: vi.fn(), editorMode: false, canvasRef: { current: null },
    })(runRecord({ run_id: 'run-3' }));

    expect(error).toHaveBeenCalledWith('No se pudo cargar el flujo de trabajo', {
      message: 'La ejecución no tiene una instantánea de flujo de trabajo asociada',
    });
    expect(i18n.language).toBe('es');
  });
});

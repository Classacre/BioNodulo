import { describe, expect, it } from 'vitest';
import type { RunRecord } from '../types';

function runRecord(partial: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return {
    run_id: partial.run_id,
    status: 'pending',
    workflow_name: '',
    node_statuses: [],
    node_outputs: {},
    execution_plan: [],
    previews: {},
    artifacts: {},
    ...partial,
  };
}

describe('console action copy i18n', () => {
  it('returns queue and history action copy from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');
    const { makeConsoleActionCopy } = await import('../utils/consoleActionCopy');

    await setLanguage('es');

    const copy = makeConsoleActionCopy(i18n.t);
    const namedRun = runRecord({ run_id: 'run-1', workflow_name: 'RNA-seq' });
    const unnamedRun = runRecord({ run_id: 'run-2' });

    expect(copy.cancelRunDialog(namedRun)).toMatchObject({
      title: '¿Cancelar ejecución?',
      message: '¿Cancelar RNA-seq?',
      confirmLabel: 'Cancelar ejecución',
      tone: 'danger',
    });
    expect(copy.clearQueueDialog()).toMatchObject({
      title: '¿Limpiar cola?',
      message: '¿Quitar todas las ejecuciones pendientes de la cola?',
      confirmLabel: 'Limpiar cola',
      tone: 'warning',
    });
    expect(copy.clearHistoryDialog()).toMatchObject({
      title: '¿Limpiar historial?',
      message: '¿Quitar todas las ejecuciones completadas del historial? Esta acción no se puede deshacer.',
      confirmLabel: 'Limpiar historial',
      tone: 'warning',
    });
    expect(copy.retryWorkflowName(unnamedRun)).toBe('Flujo de trabajo sin título (reintento)');
    expect(copy.retryWorkflowName(unnamedRun)).not.toBe('Workflow sin título (reintento)');
    expect(copy.loadedRunWorkflowName(namedRun)).toBe('RNA-seq run-1');
    expect(copy.loadedRunWorkflowName(unnamedRun)).toBe('Ejecución run-2');
    expect(copy.toast.workflowLoadedFromRun).toBe('Flujo de trabajo cargado desde la ejecución');
    expect(copy.toast.workflowLoadedFromRun).not.toBe('Workflow cargado desde la ejecución');
    expect(copy.toast.retryQueued).toBe('Reintento en cola');
    expect(copy.toast.queueCleared).toBe('Cola limpiada');
    expect(copy.toast.historyCleared).toBe('Historial limpiado');
    expect(copy.error.noRunWorkflowSnapshot).toBe('La ejecución no tiene una instantánea de flujo de trabajo asociada');
    expect(copy.error.noRunWorkflowSnapshot).not.toBe('La ejecución no tiene una instantánea de workflow asociada');
    expect(copy.error.couldNotLoadWorkflow).toBe('No se pudo cargar el flujo de trabajo');
    expect(copy.error.couldNotLoadWorkflow).not.toBe('No se pudo cargar el workflow');
    expect(copy.error.couldNotDeleteRun).toBe('No se pudo eliminar la ejecución');
  });
});

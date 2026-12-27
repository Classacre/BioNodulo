import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { openWorkflowAtom, openWorkflowNamesAtom } from '../state/openTab';
import { resumeCheckpointAtom } from '../state/runAtoms';

const runtimeMocks = vi.hoisted(() => ({
  useWorkflowRuntimeArtifacts: vi.fn(),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../hooks/workflow/useWorkflowRuntimeArtifacts', () => runtimeMocks);
vi.mock('../state/logging', () => loggingMock);
const dialogMock = vi.hoisted(() => ({ confirmDialog: vi.fn() }));
vi.mock('../components/ui', async importOriginal => ({ ...(await importOriginal<typeof import('../components/ui')>()), ...dialogMock }));

describe('RuntimeArtifactsPanel', () => {
  const evaluateWorkflowTriggers = vi.fn();
  const resolveCheckpoint = vi.fn();
  const resolvePauseRequest = vi.fn();
  const refresh = vi.fn();
  const onClose = vi.fn();
  const onResumeCheckpointSelect = vi.fn();
  let originalLocalStorage: Storage;

  beforeEach(() => {
    originalLocalStorage = window.localStorage;
    evaluateWorkflowTriggers.mockReset();
    resolveCheckpoint.mockReset();
    resolvePauseRequest.mockReset();
    refresh.mockReset();
    onClose.mockReset();
    onResumeCheckpointSelect.mockReset();
    loggingMock.logError.mockReset();
    runtimeMocks.useWorkflowRuntimeArtifacts.mockReset();
    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: {
        exists: true,
        manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
        manifest: {
          checkpoints: {
            after_qc: { checkpoint_name: 'after_qc', node_id: 'qc-node' },
            after_align: { checkpoint_name: 'after_align', node_id: 'align-node' },
          },
        },
      },
      pauseRequests: {
        pause_requests_dir: '/workspace/pause_requests',
        count: 2,
        pause_requests: [
          {
            node_id: 'pause-node',
            status: 'waiting',
            message: 'Review sample QC',
            pause_file: '/workspace/pause_requests/pause-node.json',
          },
          {
            node_id: 'approved-node',
            status: 'approved',
            approved: true,
          },
        ],
        errors: [],
      },
      workflowTriggers: {
        trigger_dir: '/workspace/workflow_triggers',
        count: 2,
        triggers: [
          { trigger_type: 'schedule', target_workflow: 'weekly-qc', status: 'active' },
          { trigger_type: 'file_watch', target_workflow: 'import-watch', status: 'active' },
        ],
        errors: [],
      },
      triggerEvaluation: {
        due_schedule_triggers: [{ trigger_type: 'schedule', target_workflow: 'weekly-qc' }],
        due_schedule_count: 1,
        due_file_watch_triggers: [{ trigger_type: 'file_watch', target_workflow: 'import-watch' }],
        due_file_watch_count: 1,
        submitted_runs: [],
        submitted_run_count: 0,
        errors: [],
      },
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });
  });

  afterEach(() => {
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: originalLocalStorage,
    });
  });

  it('renders runtime artifacts and exposes trigger and pause actions', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Artefactos de ejecución')).toBeInTheDocument();
    expect(screen.getByText('2 puntos de control')).toBeInTheDocument();
    expect(screen.getByText('after_qc')).toBeInTheDocument();
    expect(screen.getByText('Review sample QC')).toBeInTheDocument();
    expect(screen.getByText('weekly-qc')).toBeInTheDocument();
    expect(screen.getByText('1 activador programado pendiente')).toBeInTheDocument();
    expect(screen.getByText('1 activador de archivo pendiente')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Evaluar activadores' }));
    await waitFor(() => expect(evaluateWorkflowTriggers).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: 'Reanudar desde aquí la próxima ejecución: after_qc' }));
    await waitFor(() => expect(resolveCheckpoint).toHaveBeenCalledWith({ checkpoint_name: 'after_qc' }));

    fireEvent.click(screen.getByRole('button', { name: 'Aprobar pause-node' }));
    await waitFor(() => expect(resolvePauseRequest).toHaveBeenCalledWith({
      action: 'approve',
      node_id: 'pause-node',
      pause_file: '/workspace/pause_requests/pause-node.json',
    }));

    fireEvent.click(screen.getByRole('button', { name: 'Rechazar pause-node' }));
    await waitFor(() => expect(resolvePauseRequest).toHaveBeenLastCalledWith({
      action: 'reject',
      node_id: 'pause-node',
      pause_file: '/workspace/pause_requests/pause-node.json',
    }));
  });

  it('logs runtime artifact action failures while localizing inline errors', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    const evaluateError = new Error('evaluation failed');
    const submitError = new Error('submission failed');
    const pauseError = new Error('pause resolve failed');
    const checkpointError = new Error('checkpoint resolve failed');

    evaluateWorkflowTriggers
      .mockRejectedValueOnce(evaluateError)
      .mockRejectedValueOnce(submitError);
    resolvePauseRequest.mockRejectedValueOnce(pauseError);
    resolveCheckpoint.mockRejectedValueOnce(checkpointError);

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    fireEvent.click(screen.getByRole('button', { name: 'Evaluar activadores' }));
    await waitFor(() => expect(screen.getByText('No se pudieron evaluar los activadores de flujo de trabajo: evaluation failed')).toBeInTheDocument());
    expect(screen.queryByText('evaluation failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('runtimeArtifacts.workflowTriggers.evaluate', evaluateError);

    fireEvent.click(screen.getByRole('button', { name: 'Enviar activadores pendientes' }));
    await waitFor(() => expect(screen.getByText('No se pudieron enviar los activadores pendientes: submission failed')).toBeInTheDocument());
    expect(screen.queryByText('submission failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('runtimeArtifacts.workflowTriggers.submitDue', submitError);

    fireEvent.click(screen.getByRole('button', { name: 'Aprobar pause-node' }));
    await waitFor(() => expect(screen.getByText('No se pudo resolver la solicitud de pausa: pause resolve failed')).toBeInTheDocument());
    expect(screen.queryByText('pause resolve failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('runtimeArtifacts.pauseRequests.resolve', pauseError);

    fireEvent.click(screen.getByRole('button', { name: 'Reanudar desde aquí la próxima ejecución: after_qc' }));
    await waitFor(() => expect(screen.getByText('No se pudo resolver el punto de control: checkpoint resolve failed')).toBeInTheDocument());
    expect(screen.queryByText('checkpoint resolve failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('runtimeArtifacts.checkpoints.resolve', checkpointError);
  });

  it('localizes workflow trigger and submitted run metadata labels', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: { exists: false, manifest_path: '/workspace/checkpoints/checkpoint_manifest.json', manifest: {} },
      pauseRequests: { pause_requests_dir: '/workspace/pause_requests', count: 0, pause_requests: [], errors: [] },
      workflowTriggers: {
        trigger_dir: '/workspace/workflow_triggers',
        count: 2,
        triggers: [
          { trigger_type: 'schedule', target_workflow: 'weekly-qc', status: 'active' },
          { trigger_type: 'file_watch', target_workflow: 'import-watch', status: 'active' },
        ],
        errors: [],
      },
      triggerEvaluation: {
        due_schedule_triggers: [],
        due_schedule_count: 0,
        due_file_watch_triggers: [],
        due_file_watch_count: 0,
        submitted_runs: [
          { status: 'submitted', run_id: 'weekly-qc-run', target_workflow: 'weekly-qc' },
          { status: 'skipped', reason: 'already_submitted', target_workflow: 'weekly-qc' },
        ],
        submitted_run_count: 1,
        errors: [],
      },
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('programado · activo')).toBeInTheDocument();
    expect(screen.getByText('vigilancia de archivos · activo')).toBeInTheDocument();
    expect(screen.getByText('weekly-qc · enviado')).toBeInTheDocument();
    expect(screen.getByText('weekly-qc · omitido')).toBeInTheDocument();
    expect(screen.getByText('already_submitted')).toBeInTheDocument();
    expect(screen.queryByText('schedule · active')).not.toBeInTheDocument();
    expect(screen.queryByText('file_watch · active')).not.toBeInTheDocument();
    expect(screen.queryByText('weekly-qc · submitted')).not.toBeInTheDocument();
    expect(screen.queryByText('weekly-qc · skipped')).not.toBeInTheDocument();
  });

  describe('triggers that a run left', () => {
    const confirmWorkflowTrigger = vi.fn();
    const removeWorkflowTrigger = vi.fn();
    const schedule = {
      name: 'schedule_later.json', trigger_file: '/w/workflow_triggers/schedule_later.json', trigger_type: 'schedule', status: 'registered',
      target_workflow: 'A harmless label', cron_expression: '0 2 * * *', timezone: 'UTC', next_run_at_utc: '2030-01-01T02:00:00+00:00',
      payload: { workflow: { name: 'What really runs', nodes: [{ id: 'a' }, { id: 'b' }], edges: [] } }, fingerprint: 'f1', confirmed: false,
    };
    const watch = {
      name: 'file_watch_in.json', trigger_file: '/w/workflow_triggers/file_watch_in.json', trigger_type: 'file_watch', status: 'registered',
      target_workflow: 'Import', watch_event: 'create', watch_path: '/data/inbox', workflow: { name: 'Import', nodes: [{ id: 'a' }], edges: [] },
      fingerprint: 'f2', confirmed: true,
    };

    async function show(more: Record<string, unknown> = {}, language: 'en' | 'es' = 'en') {
      const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
      const { setLanguage } = await import('../i18n');
      await setLanguage(language);
      runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
        ...runtimeMocks.useWorkflowRuntimeArtifacts(), triggerEvaluation: null, confirmWorkflowTrigger, removeWorkflowTrigger,
        workflowTriggers: { trigger_dir: '/w', count: 2, triggers: [schedule, watch], errors: [] }, ...more,
      });
      render(<RuntimeArtifactsPanel onClose={onClose} />);
    }

    beforeEach(() => {
      confirmWorkflowTrigger.mockReset().mockResolvedValue(undefined);
      removeWorkflowTrigger.mockReset().mockResolvedValue(undefined);
      dialogMock.confirmDialog.mockReset().mockResolvedValue(true);
    });

    it('say what they start and when, and which wait for a confirmation', async () => {
      await show();
      const line = screen.getByText(/What really runs/);
      expect(line).toHaveTextContent('Starts the workflow "What really runs" (2 steps) on the schedule 0 2 * * * (UTC). Next due: ');
      expect(screen.getByText('Starts the workflow "Import" (1 step) when something new lies in /data/inbox.')).toBeInTheDocument();
      expect(screen.getByText(/^Not confirmed:/)).toBeInTheDocument();
      expect(screen.getByText(/^Confirmed:/)).toBeInTheDocument();
      expect(screen.getAllByRole('button', { name: /^Confirm / }).map(button => button.getAttribute('aria-label'))).toEqual(['Confirm schedule_later.json']);
      expect(screen.getAllByRole('button', { name: /^Remove / })).toHaveLength(2);
    });

    it('are confirmed after a question that names the workflow, as they were shown', async () => {
      await show();
      dialogMock.confirmDialog.mockResolvedValueOnce(false);
      fireEvent.click(screen.getByRole('button', { name: 'Confirm schedule_later.json' }));
      await waitFor(() => expect(dialogMock.confirmDialog).toHaveBeenCalledTimes(1));
      const { container } = render(<>{dialogMock.confirmDialog.mock.calls[0][0].message}</>);
      expect(container).toHaveTextContent('Starts the workflow "What really runs" (2 steps) on the schedule 0 2 * * * (UTC).');
      expect(container).toHaveTextContent('It can start again at each due time');
      expect(confirmWorkflowTrigger).not.toHaveBeenCalled();

      fireEvent.click(screen.getByRole('button', { name: 'Confirm schedule_later.json' }));
      await waitFor(() => expect(confirmWorkflowTrigger).toHaveBeenCalledWith('schedule_later.json', 'f1'));
    });

    it('are removed after a question, and so is a record that cannot be read', async () => {
      await show({ workflowTriggers: {
        trigger_dir: '/w', count: 1, triggers: [schedule], errors: [{ trigger_file: '/w/schedule_bad.json', name: 'schedule_bad.json', error: 'not valid JSON' }],
      } });
      expect(screen.getByText('not valid JSON')).toBeInTheDocument();
      dialogMock.confirmDialog.mockResolvedValueOnce(false);
      fireEvent.click(screen.getByRole('button', { name: 'Remove schedule_bad.json' }));
      await waitFor(() => expect(dialogMock.confirmDialog).toHaveBeenCalledTimes(1));
      expect(dialogMock.confirmDialog.mock.calls[0][0].message).toContain('The runs it started stay.');
      expect(removeWorkflowTrigger).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'Remove schedule_bad.json' }));
      await waitFor(() => expect(removeWorkflowTrigger).toHaveBeenCalledWith('schedule_bad.json'));
    });

    it('say why nothing was started, and why a confirmation or a removal failed', async () => {
      const evaluation = {
        due_schedule_triggers: [], due_schedule_count: 1, due_file_watch_triggers: [], due_file_watch_count: 0, submitted_run_count: 0,
        submitted_runs: [{ status: 'skipped', reason: 'not_confirmed', target_workflow: 'A harmless label' }],
        errors: [{ kind: 'evaluation', error: 'schedule trigger file is not valid JSON' }],
      };
      confirmWorkflowTrigger.mockRejectedValueOnce(new Error('A run has changed this trigger'));
      removeWorkflowTrigger.mockRejectedValueOnce(new Error('in use'));
      await show({ triggerEvaluation: evaluation }, 'es');
      expect(screen.getByText('Pendiente, pero sin confirmar, así que no se inició nada. Confírmalo en la lista de abajo.')).toBeInTheDocument();
      expect(screen.getByText('schedule trigger file is not valid JSON')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Confirmar schedule_later.json' }));
      expect(await screen.findByText('El activador no se confirmó: A run has changed this trigger')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Quitar schedule_later.json' }));
      expect(await screen.findByText('El activador no se quitó: in use')).toBeInTheDocument();
    });
  });

  it('selects a resolved checkpoint for run resume options', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');

    resolveCheckpoint.mockResolvedValueOnce({
      found: true,
      manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
      checkpoint: {
        checkpoint_name: 'after_qc',
        checkpoint_path: '/workspace/checkpoints/after_qc.json',
        run_id: 'run-1',
        node_id: 'qc-node',
        node_outputs: { report: 'qc.html' },
      },
    });

    render(
      <RuntimeArtifactsPanel
        onClose={onClose}
        onResumeCheckpointSelect={onResumeCheckpointSelect}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Resume next run from here: after_qc' }));

    await waitFor(() => expect(onResumeCheckpointSelect).toHaveBeenCalledWith({
      label: 'after_qc / qc-node',
      checkpoint: {
        checkpoint_name: 'after_qc',
        checkpoint_path: '/workspace/checkpoints/after_qc.json',
        run_id: 'run-1',
        node_id: 'qc-node',
        node_outputs: { report: 'qc.html' },
      },
    }));
  });

  it('says that the next run of the open workflow resumes from the chosen checkpoint, until it did', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const store = getDefaultStore();
    store.set(openWorkflowAtom, { id: 'wf', version: '1', app: 'bionodulo', name: 'Exome', description: '', nodes: [], edges: [], outputs: {} });
    store.set(openWorkflowNamesAtom, { wf: 'Exome' });
    render(<RuntimeArtifactsPanel onClose={onClose} onResumeCheckpointSelect={selection => store.set(resumeCheckpointAtom, selection, 'wf')} />);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();

    act(() => store.set(resumeCheckpointAtom, { label: 'after_qc / qc-node', checkpoint: { checkpoint_name: 'after_qc' } }));
    expect(screen.getByRole('status')).toHaveTextContent('The next run of "Exome" starts from this checkpoint. It counts for that run only.');
    expect(screen.getByText('after_qc / qc-node')).toBeInTheDocument();

    act(() => store.set(resumeCheckpointAtom, null));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    act(() => store.set(openWorkflowAtom, null));
  });

  it('renders loading and error states', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: null,
      pauseRequests: null,
      workflowTriggers: null,
      triggerEvaluation: null,
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: true,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    const { rerender } = render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Cargando...')).toBeInTheDocument();

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: null,
      pauseRequests: null,
      workflowTriggers: null,
      triggerEvaluation: null,
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: new Error('backend unavailable'),
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    rerender(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('backend unavailable')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Actualizar' }));
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it('surfaces the latest resolved checkpoint', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: {
        exists: true,
        manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
        manifest: { checkpoints: {} },
      },
      pauseRequests: { pause_requests_dir: '/workspace/pause_requests', count: 0, pause_requests: [], errors: [] },
      workflowTriggers: { trigger_dir: '/workspace/workflow_triggers', count: 0, triggers: [], errors: [] },
      triggerEvaluation: null,
      lastResolvedCheckpoint: {
        found: true,
        manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
        checkpoint: {
          checkpoint_name: 'after_annotation',
          checkpoint_path: '/workspace/checkpoints/after_annotation.json',
          node_id: 'checkpoint-node',
        },
      },
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Punto de control resuelto')).toBeInTheDocument();
    expect(screen.getByText('after_annotation')).toBeInTheDocument();
    expect(screen.getByText('/workspace/checkpoints/after_annotation.json')).toBeInTheDocument();
  });

  it('labels checkpoints as manifest-only when executor resume is unavailable', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: {
        exists: true,
        manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
        resume_manifest_supported: true,
        resume_supported: false,
        resume_note: 'Checkpoint artifact and resume manifest written; executor-level resume is not implemented yet.',
        manifest: {
          version: '1.0',
          checkpoints: {
            '/workspace/checkpoints/after_annotation.json': {
              checkpoint_name: 'after_annotation',
              node_id: 'checkpoint-node',
            },
          },
        },
      },
      pauseRequests: { pause_requests_dir: '/workspace/pause_requests', count: 0, pause_requests: [], errors: [] },
      workflowTriggers: { trigger_dir: '/workspace/workflow_triggers', count: 0, triggers: [], errors: [] },
      triggerEvaluation: null,
      lastResolvedCheckpoint: {
        found: true,
        manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
        resume_manifest_supported: true,
        resume_supported: false,
        resume_note: 'Checkpoint artifact and resume manifest written; executor-level resume is not implemented yet.',
        checkpoint: {
          checkpoint_name: 'after_annotation',
          checkpoint_path: '/workspace/checkpoints/after_annotation.json',
          node_id: 'checkpoint-node',
        },
      },
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Solo manifiesto')).toBeInTheDocument();
    expect(screen.getAllByText('Reanudación por ejecutor no disponible')).toHaveLength(2);
  });

  it('labels pause requests when blocking pause is available', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: { exists: false, manifest_path: '/workspace/checkpoints/checkpoint_manifest.json', manifest: {} },
      pauseRequests: {
        pause_requests_dir: '/workspace/pause_requests',
        count: 1,
        review_decision_supported: true,
        engine_pause_supported: true,
        pause_note: 'Review request decisions and executor-level blocking pause/resume are supported.',
        pause_requests: [
          {
            node_id: 'pause-node',
            status: 'waiting',
            message: 'Review sample QC',
            pause_file: '/workspace/pause_requests/pause-node.json',
            engine_pause_supported: true,
          },
        ],
        errors: [],
      },
      workflowTriggers: { trigger_dir: '/workspace/workflow_triggers', count: 0, triggers: [], errors: [] },
      triggerEvaluation: null,
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Pausa bloqueante disponible')).toBeInTheDocument();
  });

  it('labels workflow triggers as pollable metadata when run submission is unavailable', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: { exists: false, manifest_path: '/workspace/checkpoints/checkpoint_manifest.json', manifest: {} },
      pauseRequests: { pause_requests_dir: '/workspace/pause_requests', count: 0, pause_requests: [], errors: [] },
      workflowTriggers: {
        trigger_dir: '/workspace/workflow_triggers',
        count: 1,
        scheduler_runner_contract_supported: true,
        file_watch_runner_contract_supported: true,
        run_submission_supported: false,
        workflow_trigger_note: 'Workflow trigger registrations are pollable metadata; evaluation does not submit workflow runs.',
        triggers: [{ trigger_type: 'schedule', target_workflow: 'weekly-qc', status: 'registered' }],
        errors: [],
      },
      triggerEvaluation: null,
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Solo metadatos consultables')).toBeInTheDocument();
    expect(screen.getByText('Envío de ejecuciones no disponible')).toBeInTheDocument();
    expect(screen.getByText('No envía ejecuciones de flujo de trabajo')).toBeInTheDocument();
  });

  it('submits due workflow triggers and renders submission results', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: { exists: false, manifest_path: '/workspace/checkpoints/checkpoint_manifest.json', manifest: {} },
      pauseRequests: { pause_requests_dir: '/workspace/pause_requests', count: 0, pause_requests: [], errors: [] },
      workflowTriggers: {
        trigger_dir: '/workspace/workflow_triggers',
        count: 1,
        scheduler_runner_contract_supported: true,
        durable_scheduler_supported: true,
        file_watch_runner_contract_supported: true,
        polling_file_watcher_supported: true,
        run_submission_supported: false,
        workflow_trigger_note: 'Workflow trigger registrations are pollable metadata; durable evaluation can submit embedded workflows.',
        triggers: [{ trigger_type: 'schedule', target_workflow: 'weekly-qc', status: 'registered' }],
        errors: [],
      },
      triggerEvaluation: {
        due_schedule_triggers: [{ trigger_type: 'schedule', target_workflow: 'weekly-qc' }],
        due_schedule_count: 1,
        due_file_watch_triggers: [],
        due_file_watch_count: 0,
        submitted_runs: [
          { status: 'submitted', run_id: 'weekly-qc-run', target_workflow: 'weekly-qc' },
          { status: 'skipped', reason: 'already_submitted', target_workflow: 'weekly-qc' },
        ],
        submitted_run_count: 1,
        errors: [],
        run_submission_supported: true,
      },
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('1 ejecución de flujo de trabajo enviada')).toBeInTheDocument();
    expect(screen.getByText('weekly-qc-run')).toBeInTheDocument();
    expect(screen.getByText('already_submitted')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Enviar activadores pendientes' }));
    await waitFor(() => expect(evaluateWorkflowTriggers).toHaveBeenCalledWith(undefined, { submitRuns: true }));
  });

  it('renders sparse runtime artifact fallbacks from the active locale', async () => {
    const { default: RuntimeArtifactsPanel } = await import('../components/panels/RuntimeArtifactsPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    runtimeMocks.useWorkflowRuntimeArtifacts.mockReturnValue({
      checkpointManifest: { exists: false, manifest_path: '/workspace/checkpoints/checkpoint_manifest.json', manifest: {} },
      pauseRequests: {
        pause_requests_dir: '/workspace/pause_requests',
        count: 1,
        pause_requests: [{ approved: false }],
        errors: [],
      },
      workflowTriggers: {
        trigger_dir: '/workspace/workflow_triggers',
        count: 1,
        triggers: [{}],
        errors: [],
      },
      triggerEvaluation: {
        due_schedule_triggers: [],
        due_schedule_count: 0,
        due_file_watch_triggers: [],
        due_file_watch_count: 0,
        submitted_runs: [{}],
        submitted_run_count: 0,
        errors: [],
      },
      lastResolvedCheckpoint: null,
      lastResolvedPauseRequest: null,
      loading: false,
      error: null,
      refresh,
      evaluateWorkflowTriggers,
      resolveCheckpoint,
      resolvePauseRequest,
    });

    render(<RuntimeArtifactsPanel onClose={onClose} />);

    expect(screen.getByText('Artefactos de ejecución')).toBeInTheDocument();
    expect(screen.getByText('Puntos de control')).toBeInTheDocument();
    expect(screen.getByText('0 puntos de control')).toBeInTheDocument();
    // What a checkpoint is, how to get one, and that a failed run needs none.
    expect(screen.getByText('No hay puntos de control registrados.')).toBeInTheDocument();
    expect(screen.getByText(/Añade el paso «Checkpoint» detrás de una parte larga/)).toBeInTheDocument();
    expect(screen.getByText(/Tras una ejecución fallida no te hace falta ninguno/)).toBeInTheDocument();
    expect(screen.getByText('Solicitud de pausa')).toBeInTheDocument();
    expect(screen.getByText('1 · rechazado')).toBeInTheDocument();
    expect(screen.getByText('Activador de flujo de trabajo')).toBeInTheDocument();
    expect(screen.getByText('1 activador de flujo de trabajo')).toBeInTheDocument();
    expect(screen.getByText('Ejecución de activador de flujo de trabajo')).toBeInTheDocument();
    expect(screen.queryByText('pause request')).not.toBeInTheDocument();
    expect(screen.queryByText('workflow trigger run')).not.toBeInTheDocument();
    expect(screen.queryByText(/workflow/)).not.toBeInTheDocument();
    expect(screen.queryByText(/checkpoint/)).not.toBeInTheDocument();
    expect(screen.queryByText(/trigger/)).not.toBeInTheDocument();
  });
});

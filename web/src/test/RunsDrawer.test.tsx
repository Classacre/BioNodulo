import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord } from '../types';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { runsAtom } from '../state/runs';

const cloudMocks = vi.hoisted(() => ({ call: vi.fn(), runtime: undefined as unknown }));
vi.mock('../api/website', () => ({ call: cloudMocks.call }));
vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => cloudMocks.runtime }));

function runRecord(partial: Partial<RunRecord> & Pick<RunRecord, 'run_id' | 'status'>): RunRecord {
  return {
    workflow_name: '',
    node_statuses: [],
    node_outputs: {},
    execution_plan: [],
    previews: {},
    artifacts: {},
    ...partial,
  };
}

/** The drawer reads the run list from the runs store, newest first. */
function storeWithRuns(runs: RunRecord[], store = createStore()) {
  store.set(runsAtom, runs);
  return store;
}

describe('RunsDrawer', () => {
  beforeEach(() => {
    cloudMocks.call.mockReset();
    cloudMocks.runtime = undefined;
  });

  afterEach(() => {
    cloudMocks.runtime = undefined;
  });

  it('renders queued and historical runs in one right-side drawer', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const { setLanguage } = await import('../i18n');
    const onClose = vi.fn();
    const onCancelRun = vi.fn();
    const onLoadRunWorkflow = vi.fn();

    await setLanguage('es');

    render(
      <Provider store={storeWithRuns([
        runRecord({
          run_id: 'pending-run-1',
          status: 'pending',
          workflow_name: 'Queued workflow',
          execution_plan: ['input', 'qc'],
        }),
        runRecord({
          run_id: 'completed-run-1',
              status: 'completed',
              workflow_name: 'Completed workflow',
          execution_plan: ['input', 'qc'],
          node_statuses: [
            { node_id: 'input', status: 'completed' },
            { node_id: 'qc', status: 'completed' },
          ],
          end_time: '2026-06-12T12:00:00.000Z',
        }),
      ])}>
        <RunsDrawer
          open
          onCancelRun={onCancelRun}
          onClose={onClose}
          onLoadRunWorkflow={onLoadRunWorkflow}
        />
      </Provider>,
    );

    const drawer = screen.getByRole('complementary', { name: 'Ejecuciones' });
    expect(drawer).toHaveClass('runs-drawer');
    expect(within(drawer).getByText('Queued workflow')).toBeInTheDocument();
    expect(within(drawer).getByText('Completed workflow')).toBeInTheDocument();
    const filters = within(drawer).getByRole('radiogroup', { name: 'Filtrar ejecuciones por estado' });
    expect(within(filters).getByRole('radio', { name: 'En ejecución 1' })).toBeInTheDocument();
    expect(within(filters).getByRole('radio', { name: 'Terminadas 1' })).toBeInTheDocument();

    fireEvent.click(within(drawer).getByRole('button', { name: 'Cancelar' }));
    expect(onCancelRun).toHaveBeenCalledWith(expect.objectContaining({ run_id: 'pending-run-1' }));

    fireEvent.change(within(drawer).getByRole('searchbox', { name: 'Filtrar ejecuciones' }), {
      target: { value: 'Completed' },
    });
    expect(within(drawer).queryByText('Queued workflow')).not.toBeInTheDocument();
    expect(within(drawer).getByText('Completed workflow')).toBeInTheDocument();

    fireEvent.click(within(drawer).getByTitle('Cerrar ejecuciones'));
    expect(onClose).toHaveBeenCalled();
  });

  it('shows cloud monitoring warnings visibly without turning the queued run into a failure', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const onCancelRun = vi.fn();
    const run = runRecord({ run_id: 'delayed-cloud', status: 'pending', options: { cloud: true },
      workflow_name: 'Waiting example', cloud_monitoring_warning: {
        kind: 'startup-delayed', message: 'No worker progress received. Last confirmed status: Queued.',
        last_successful_check_at: '2026-10-23T05:39:35Z',
      } });
    const store = storeWithRuns([run]);
    render(<Provider store={store}><RunsDrawer open onClose={() => undefined} onCancelRun={onCancelRun} /></Provider>);
    expect(screen.getByRole('status')).toHaveTextContent('No worker progress received');
    expect(screen.getByRole('status').querySelector('time')).toBeNull();
    expect(screen.getByText('Waiting example').closest('.queue-run-card')?.querySelector('time')).toHaveAttribute('dateTime', '2026-10-23T05:39:35Z');
    expect(screen.getByText('Waiting example').closest('.queue-run-card')).toHaveClass('is-pending');
    expect(onCancelRun).not.toHaveBeenCalled();
    const announcement = screen.getByRole('status').textContent;
    act(() => store.set(runsAtom, [{ ...run, cloud_monitoring_warning: {
      ...run.cloud_monitoring_warning!, last_successful_check_at: '2026-10-23T05:40:35Z',
    } }]));
    expect(screen.getByRole('status')).toHaveTextContent(announcement!);
    expect(screen.getByRole('status').querySelector('time')).toBeNull();
    expect(screen.getByText('Waiting example').closest('.queue-run-card')?.querySelector('time')).toHaveAttribute('dateTime', '2026-10-23T05:40:35Z');
    act(() => store.set(runsAtom, [{ ...run, cloud_monitoring_warning: undefined }]));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('shows committed cloud outputs and obtains a fresh verified link through the MCP host', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const openLink = vi.fn().mockResolvedValue(undefined);
    cloudMocks.runtime = { openLink };
    cloudMocks.call.mockResolvedValue({ outputs: [{
      key: 'team/run/result.bam', name: 'result.bam', size: 1024,
      sha256: 'abc', url: 'https://files.example/fresh',
    }] });
    render(<Provider store={storeWithRuns([runRecord({
      run_id: 'run-1', status: 'completed', workflow_name: 'Cloud run',
      cloud_outputs: [{ key: 'team/run/result.bam', name: 'result.bam', size: 1024, sha256: 'abc', url: 'https://files.example/expired' }],
      credits_used: 1.5, duration_ms: 2500,
    })])}><RunsDrawer open onClose={() => undefined} /></Provider>);
    expect(screen.getByText('Verified outputs (1)')).toBeInTheDocument();
    expect(screen.getByText('1.5 credits used')).toBeInTheDocument();
    expect(screen.getByText('2.5 s')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Download result.bam' }));
    await vi.waitFor(() => expect(openLink).toHaveBeenCalledWith('https://files.example/fresh'));
    expect(cloudMocks.call).toHaveBeenCalledWith('/runs/run-1/outputs');
  });

  it('tells outputs of the same name apart by their place in the run', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const places = ['each/iterations/0001/call/run/align', 'each/iterations/0002/call/run/align'];
    render(<Provider store={storeWithRuns([runRecord({
      run_id: 'run-1', status: 'completed', cloud_outputs: [
        ...places.map(place => ({ key: `team/run-1/${place}/out.bam`, name: 'out.bam', size: 1, sha256: 'abc', url: 'https://files.example/x' })),
        { key: 'team/run-1/top.txt', name: 'top.txt', size: 1, sha256: 'abc', url: 'https://files.example/x' },
      ],
    })])}><RunsDrawer open onClose={() => undefined} /></Provider>);
    for (const place of places) expect(screen.getByText(place).parentElement).toHaveTextContent(`out.bam${place}`);
    expect(screen.getByText('top.txt').querySelector('small')).toBeNull();
  });

  it('shows download verification failures without opening an output link', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const openLink = vi.fn();
    cloudMocks.runtime = { openLink };
    cloudMocks.call.mockRejectedValue(new Error('Committed outputs are temporarily unavailable.'));
    render(<Provider store={storeWithRuns([runRecord({
      run_id: 'run-2', status: 'completed', cloud_outputs: [
        { key: 'team/run/result.bam', name: 'result.bam', size: 1, sha256: 'abc', url: 'https://files.example/expired' },
      ],
    })])}><RunsDrawer open onClose={() => undefined} /></Provider>);
    fireEvent.click(screen.getByRole('button', { name: 'Download result.bam' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Committed outputs are temporarily unavailable.');
    expect(openLink).not.toHaveBeenCalled();
  });

  it.each([false, true])('does not revive a historical download after owner change, including return=%s', async returnToOwner => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const openLink = vi.fn(); cloudMocks.runtime = { openLink };
    let resolve!: (value: unknown) => void;
    cloudMocks.call.mockImplementation(() => new Promise(done => { resolve = done; }));
    const store = createStore();
    const config = (team: string) => ({ editorMode: true, user: { id: 'user' }, team: { id: team } }) as CloudConfig;
    store.set(cloudConfigAtom, config('a'));
    const output = { key: 'team/run/result.bam', name: 'result.bam', size: 1024, sha256: 'abc', url: 'https://files.example/fresh' };
    storeWithRuns([runRecord({ run_id: 'run-1', status: 'completed', cloud_outputs: [output] })], store);
    render(<Provider store={store}><RunsDrawer open onClose={() => undefined} /></Provider>);
    fireEvent.click(screen.getByRole('button', { name: 'Download result.bam' }));
    act(() => store.set(cloudConfigAtom, config('b')));
    if (returnToOwner) act(() => store.set(cloudConfigAtom, config('a')));
    await act(async () => resolve({ outputs: [output] }));
    expect(openLink).not.toHaveBeenCalled();
  });

  it('offers Clear queue and Clear history while a run of this computer is among them, and not for cloud runs alone', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const cloud = { options: { cloud: true } };
    const runs = [
      runRecord({ run_id: 'cloud-1', status: 'running', ...cloud }), runRecord({ run_id: 'local-1', status: 'pending' }),
      runRecord({ run_id: 'cloud-2', status: 'completed', ...cloud }), runRecord({ run_id: 'local-2', status: 'completed' }),
    ];
    const store = storeWithRuns(runs);
    render(<Provider store={store}><RunsDrawer open onClose={() => undefined} onClearQueue={() => undefined} onClearHistory={() => undefined} /></Provider>);
    const offered = () => ['Clear Queue', 'Clear history'].map(name => screen.queryByRole('button', { name }) !== null);
    expect(offered()).toEqual([true, true]);
    act(() => { storeWithRuns(runs.filter(run => run.options?.cloud), store); });
    expect(offered()).toEqual([false, false]);
  });

  it('renders moved queue and history controls from the active locale', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <Provider store={storeWithRuns([
        runRecord({
          run_id: 'queue-run-1',
          status: 'pending',
          execution_plan: ['node-a', 'node-b'],
          node_statuses: [{ node_id: 'node-a', status: 'running' }],
        }),
        runRecord({
          run_id: 'history-run-1',
          status: 'completed',
          workflow_name: 'Completed workflow',
          execution_plan: ['node-a'],
          node_statuses: [{ node_id: 'node-a', status: 'completed' }],
          end_time: new Date().toISOString(),
        }),
      ])}>
        <RunsDrawer
          open
          onCancelRun={() => undefined}
          onClearHistory={() => undefined}
          onClearQueue={() => undefined}
          onClose={() => undefined}
          onDeleteHistoryEntry={() => undefined}
          onLoadRunWorkflow={() => undefined}
          onMoveRun={() => undefined}
          onRetryRun={() => undefined}
        />
      </Provider>,
    );

    const drawer = screen.getByRole('complementary', { name: 'Ejecuciones' });
    expect(within(drawer).getByText('Flujo de trabajo sin título')).toBeInTheDocument();
    expect(within(drawer).queryByText('Workflow sin titulo')).not.toBeInTheDocument();
    expect(within(drawer).getByText('0/2 nodos')).toBeInTheDocument();
    expect(within(drawer).getByText('1 ejecutando')).toBeInTheDocument();
    expect(within(drawer).getByText('1 pendiente')).toBeInTheDocument();
    expect(within(drawer).getByTitle('Mover antes')).toBeInTheDocument();
    expect(within(drawer).getByTitle('Mover después')).toBeInTheDocument();
    expect(within(drawer).getByRole('button', { name: 'Cancelar' })).toBeInTheDocument();
    expect(within(drawer).getByRole('button', { name: 'Limpiar cola' })).toBeInTheDocument();
    expect(within(drawer).getByRole('searchbox', { name: 'Filtrar ejecuciones' })).toHaveAttribute('placeholder', 'Filtrar por nombre o ID de ejecución');
    const statusFilters = within(drawer).getByRole('radiogroup', { name: 'Filtrar ejecuciones por estado' });
    expect(within(statusFilters).getAllByRole('radio').map(radio => radio.textContent))
      .toEqual(['Todas 2', 'En ejecución 1', 'Terminadas 1', 'Fallidas 0', 'Canceladas 0']);
    expect(within(drawer).queryByText(/Errores|Completadas/)).not.toBeInTheDocument();
    expect(within(drawer).getByRole('button', { name: 'Comparar ejecuciones' })).toBeInTheDocument();
    expect(within(drawer).getByRole('button', { name: 'Limpiar historial' })).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole('button', { name: 'Más acciones para Completed workflow' }));
    expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual([
      'Abrir este flujo de trabajo en una pestaña nueva', 'Ejecutar de nuevo', 'Comparar con otra ejecución',
      'Copiar la ruta de la carpeta de salida', 'Copiar el ID de la ejecución', 'Eliminar ejecución',
    ]);
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });
    expect(within(drawer).getByText('Hoy')).toBeInTheDocument();

    fireEvent.change(within(drawer).getByRole('searchbox', { name: 'Filtrar ejecuciones' }), {
      target: { value: 'missing' },
    });

    expect(within(drawer).getByText('Ninguna ejecución coincide con el filtro actual.')).toBeInTheDocument();

    fireEvent.click(within(statusFilters).getByRole('radio', { name: /Canceladas/ }));
    expect(within(drawer).getByText('Ninguna ejecución coincide con el filtro actual.')).toBeInTheDocument();
  });

  it('uses the active locale for older same-year history month buckets', async () => {
    const { default: RunsDrawer } = await import('../components/layout/RunsDrawer');
    const { setLanguage } = await import('../i18n');

    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-06-07T12:00:00.000Z'));
    await setLanguage('es');

    const historyRun = runRecord({
      run_id: 'history-run-may',
      status: 'completed',
      workflow_name: 'May workflow',
      end_time: '2026-05-03T09:30:00.000Z',
    });

    render(
      <Provider store={storeWithRuns([historyRun])}>
        <RunsDrawer
          open
          onClose={() => undefined}
        />
      </Provider>,
    );

    expect(screen.getByText('mayo')).toBeInTheDocument();
    const { formatDateClock } = await import('../utils/runTime');
    expect(screen.getByText(formatDateClock(historyRun.end_time, 'es'))).toBeInTheDocument();
    expect(screen.queryByText('May')).not.toBeInTheDocument();
  });
});

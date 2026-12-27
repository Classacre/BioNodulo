import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, RunRecord } from '../types';

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

function runRecord(partial: Partial<RunRecord> & Pick<RunRecord, 'run_id' | 'status'>): RunRecord {
  return {
    run_id: partial.run_id,
    status: partial.status,
    workflow_name: '',
    node_statuses: [],
    node_outputs: {},
    execution_plan: [],
    previews: {},
    artifacts: {},
    ...partial,
  };
}

const leftRun = runRecord({
  run_id: 'left-run-123',
  status: 'completed',
  workflow_name: '',
  node_statuses: [{ node_id: 'align', status: 'completed' }],
  artifacts: { 'reports/multiqc.html': '/runs/left/multiqc.html' },
  start_time: '2026-06-04T10:15:00.000Z',
});

const rightRun = runRecord({
  run_id: 'right-run-456',
  status: 'error',
  workflow_name: 'Variant workflow',
  node_statuses: [{ node_id: 'align', status: 'error' }],
  artifacts: {},
  error: 'Variant caller failed',
  start_time: '2026-06-04T11:15:00.000Z',
});

describe('OutputDiffModal i18n', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let releaseFetches: () => void;

  beforeEach(() => {
    loggingMock.logError.mockReset();
    const fetchGate = new Promise<void>(resolve => {
      releaseFetches = resolve;
    });
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      await fetchGate;
      const url = typeof input === 'string' ? input : input.toString();
      const payload = url.includes('right-run-456') ? rightRun : leftRun;
      return new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  it('renders run comparison chrome and generated labels from the active locale', async () => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <OutputDiffModal
        runs={[leftRun, rightRun]}
        initialLeftRunId="left-run-123"
        initialRightRunId="right-run-456"
        onClose={() => undefined}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Comparar ejecuciones' })).toBeInTheDocument();
    expect(screen.getByText(/Ejecución A \(cargando...\)/)).toBeInTheDocument();
    expect(screen.getByText(/Ejecución B \(cargando...\)/)).toBeInTheDocument();
    expect(screen.getAllByRole('option', { name: /^Sin título · \d jun 2026, .* · Terminada$/ })).toHaveLength(2);
    expect(screen.getAllByRole('option', { name: /^Variant workflow · \d jun 2026, .* · Fallida$/ })).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Cerrar' }).length).toBeGreaterThan(0);

    await act(async () => {
      releaseFetches();
    });

    await waitFor(() => expect(screen.getByText('Sin título')).toBeInTheDocument());

    expect(screen.getByText('Variant workflow')).toBeInTheDocument();
    // The run and node states read as in the Runs panel.
    expect(screen.getAllByText('Terminada').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Fallida').length).toBeGreaterThan(0);
    expect(screen.getByText(/1 nodo - 1 artefacto/)).toBeInTheDocument();
    expect(screen.getByText(/1 nodo - 0 artefactos/)).toBeInTheDocument();
    expect(screen.getAllByText(/iniciada/).length).toBeGreaterThan(0);
    expect(screen.getByText(`1 nodo - 1 artefacto - iniciada ${new Date(leftRun.start_time!).toLocaleString('es')}`)).toBeInTheDocument();
    expect(screen.queryByText(`1 nodo - 1 artefacto - iniciada ${new Date(leftRun.start_time!).toLocaleString()}`)).not.toBeInTheDocument();
    expect(screen.getByText('Estado por nodo (1)')).toBeInTheDocument();
    expect(screen.getAllByText((_, node) => node?.textContent === 'alignTerminadoFallido').length).toBeGreaterThan(0);
    expect(screen.getByText('Artefactos (1)')).toBeInTheDocument();
    expect(screen.getByText('Errores')).toBeInTheDocument();
    expect(screen.getByText('mensaje')).toBeInTheDocument();
    expect(screen.queryByText('completed')).not.toBeInTheDocument();
  });

  it.each([
    { language: 'en' as const, failed: 'Failed', skipped: 'Skipped', finished: 'Finished' },
    { language: 'es' as const, failed: 'Fallido', skipped: 'Omitido', finished: 'Terminado' },
  ])('reads the engine node words of a fetched run in the shared words ($language)', async ({ language, failed, skipped, finished }) => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage(language);

    // GET /api/runs/{id} returns node statuses as the engine records them in run metadata.
    const engineStatuses = (statuses: Record<string, string>) =>
      Object.entries(statuses).map(([node_id, status]) => ({ node_id, status })) as unknown as RunRecord['node_statuses'];
    const failedRun = { ...rightRun, node_statuses: engineStatuses({ qc: 'failed', trim: 'muted', odd: 'unknown' }) };
    const earlierRun = { ...leftRun, node_statuses: engineStatuses({ qc: 'resumed', trim: 'skipped_cancelled', odd: 'unknown' }) };
    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      return new Response(JSON.stringify(url.includes('right-run-456') ? failedRun : earlierRun), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(
      <OutputDiffModal
        runs={[leftRun, rightRun]}
        initialLeftRunId="left-run-123"
        initialRightRunId="right-run-456"
        onClose={() => undefined}
      />,
    );

    const row = (text: string) => screen.getAllByText((_, node) => node?.classList.contains('diff-row') === true && node.textContent === text);
    await waitFor(() => expect(row(`qc${finished}${failed}`)).toHaveLength(1));
    expect(row(`trim${skipped}${skipped}`)).toHaveLength(1);
    // A word the editor does not know stays as the engine wrote it, never an empty cell.
    expect(row('oddunknownunknown')).toHaveLength(1);
    expect(screen.queryByText('failed')).not.toBeInTheDocument();
    expect(screen.queryByText('muted')).not.toBeInTheDocument();
  });

  it('starts with the last two runs of the open workflow and tells the runs and the steps apart', async () => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const at = (second: string, patch: Partial<RunRecord>) => runRecord({
      run_id: `Untitled_2026120110${second}`, status: 'completed', workflow_name: 'Untitled', workflow_id: 'genes',
      start_time: `2026-12-01T10:15:${second}.000Z`, end_time: `2026-12-01T10:16:${second}.000Z`, ...patch,
    });
    const runs = [
      at('50', { workflow_id: 'other', workflow_name: 'Reads' }), at('40', { status: 'error' }), at('30', { status: 'cancelled' }), at('20', {}), at('10', {}),
    ];
    const workflow = { nodes: [
      { id: 'filter_rows_55aef182', type: 'filter_rows', ui: { title: 'Only high counts' } },
      { id: 'input_file_5396419c', type: 'input_file' }, { id: 'input_file_0f76862a', type: 'input_file' },
    ] };
    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const shown = runs.find(run => String(input).endsWith(run.run_id))!;
      return new Response(JSON.stringify({ ...shown, workflow, node_statuses: workflow.nodes.map(node => ({ node_id: node.id, status: 'completed' })) }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      });
    });
    const objectInfo = { input_file: { id: 'input_file', display_name: 'Input File' } } as unknown as ObjectInfo;

    const view = render(<OutputDiffModal runs={runs} openWorkflowId="genes" objectInfo={objectInfo} onClose={() => undefined} />);
    const [left, right] = screen.getAllByRole<HTMLSelectElement>('combobox');
    expect([left.value, right.value]).toEqual([runs[1].run_id, runs[3].run_id]);
    const names = [...left.options].slice(1).map(option => option.textContent);
    expect(new Set(names).size).toBe(4);
    expect(names[1]).toMatch(/^Untitled · Dec \d, 2026, .*:15:40.* · Failed · 1 min 00 s$/);

    await waitFor(() => expect(screen.getByText('Only high counts')).toBeInTheDocument());
    expect([...document.querySelectorAll('.diff-row-label')].map(label => label.textContent)).toEqual([
      'Only high counts', 'Input File (5396419c)', 'Input File (0f76862a)',
    ]);
    view.unmount();

    // From a run's own row: the last other run of its workflow, and nothing beside it when there is none.
    const beside = (runId: string) => {
      const { unmount } = render(<OutputDiffModal runs={runs} openWorkflowId="genes" initialLeftRunId={runId} onClose={() => undefined} />);
      const values = screen.getAllByRole<HTMLSelectElement>('combobox').map(select => select.value);
      unmount();
      return values;
    };
    expect(beside(runs[4].run_id)).toEqual([runs[4].run_id, runs[1].run_id]);
    expect(beside(runs[0].run_id)).toEqual([runs[0].run_id, '']);
  });

  // GET /api/runs/{id} says failed for a run the list calls error, and dry_run,
  // interrupted or cancelled for the others.
  it.each([
    ['completed', 'Finished', 'diff-status-ok'],
    ['failed', 'Failed', 'diff-status-err'],
    ['error', 'Failed', 'diff-status-err'],
    ['cancelled', 'Cancelled', 'diff-status-warn'],
    ['interrupted', 'Stopped by restart', 'diff-status-warn'],
    ['running', 'Running', 'diff-status-run'],
    ['dry_run', 'Dry run', ''],
  ])('gives the tag of a run that is %s its colour', async (status, label, tone) => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    fetchSpy.mockImplementation(async () => new Response(JSON.stringify({ ...rightRun, status }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }));
    render(<OutputDiffModal runs={[rightRun]} initialLeftRunId="right-run-456" initialRightRunId="right-run-456" onClose={() => undefined} />);
    await waitFor(() => expect(document.querySelectorAll('.diff-status')).toHaveLength(2));
    for (const tag of document.querySelectorAll('.diff-status')) {
      expect(tag).toHaveTextContent(new RegExp(`^${label}$`, 'i'));
      expect(tag.className).toBe(`diff-status${tone && ` ${tone}`}`);
    }
  });

  it('offers the run it was opened with, also when it is not among the newest thirty', async () => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    releaseFetches();
    const runs = Array.from({ length: 40 }, (_, index) => runRecord({ run_id: `run-${index}`, status: 'completed' }));
    render(<OutputDiffModal runs={runs} initialLeftRunId="run-34" onClose={() => undefined} />);
    const [left] = screen.getAllByRole<HTMLSelectElement>('combobox');
    expect(left.value).toBe('run-34');
    expect(left.selectedOptions[0]).toHaveTextContent('run-34');
    // The empty choice, the newest thirty and that run.
    expect(left.options).toHaveLength(32);
    await waitFor(() => expect(screen.queryByText(/loading/)).not.toBeInTheDocument());
  });

  it('localizes left run fetch failures while logging the raw error', async () => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');
    const leftError = new Error('left fetch failed');

    await setLanguage('es');

    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('left-run-123')) throw leftError;
      return new Response(JSON.stringify(rightRun), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(
      <OutputDiffModal
        runs={[leftRun, rightRun]}
        initialLeftRunId="left-run-123"
        initialRightRunId="right-run-456"
        onClose={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('No se pudo cargar la ejecución izquierda')).toBeInTheDocument());
    expect(screen.queryByText('Error: left fetch failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('outputDiff.leftRun.fetch', leftError);
  });

  it('localizes right run fetch failures while logging the raw error', async () => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');
    const rightError = new Error('right fetch failed');

    await setLanguage('es');

    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('right-run-456')) throw rightError;
      return new Response(JSON.stringify(leftRun), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(
      <OutputDiffModal
        runs={[leftRun, rightRun]}
        initialLeftRunId="left-run-123"
        initialRightRunId="right-run-456"
        onClose={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('No se pudo cargar la ejecución derecha')).toBeInTheDocument());
    expect(screen.queryByText('Error: right fetch failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('outputDiff.rightRun.fetch', rightError);
  });

  it('renders empty comparison states from the active locale', async () => {
    const { default: OutputDiffModal } = await import('../components/modals/OutputDiffModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <OutputDiffModal
        runs={[]}
        onClose={() => undefined}
      />,
    );

    expect(screen.getAllByText('Ninguna ejecución seleccionada')).toHaveLength(2);
    expect(screen.getByText('Estado por nodo (0)')).toBeInTheDocument();
    expect(screen.getByText('No hay nodos en ninguna ejecución.')).toBeInTheDocument();
    expect(screen.getByText('Artefactos (0)')).toBeInTheDocument();
    expect(screen.getByText('Ninguna ejecución produjo artefactos todavía.')).toBeInTheDocument();
    expect(screen.getAllByText('- elige una ejecución -')).toHaveLength(2);
  });
});

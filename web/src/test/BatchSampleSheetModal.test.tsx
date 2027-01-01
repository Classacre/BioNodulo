import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createStore, Provider } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow, WorkflowNode } from '../types';
import type { SampleSheetRun } from '../components/modals/BatchSampleSheetModal';

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

function node(partial: Partial<WorkflowNode> & Pick<WorkflowNode, 'id' | 'type'>): WorkflowNode {
  return {
    id: partial.id,
    type: partial.type,
    position: partial.position ?? [0, 0],
    params: partial.params ?? {},
    node_info: partial.node_info,
    parentId: partial.parentId,
    ui: partial.ui,
  };
}

function workflow(partial: Partial<Workflow>): Workflow {
  return {
    version: '1.0',
    app: 'BioNodulo',
    name: partial.name ?? '',
    description: partial.description ?? '',
    nodes: partial.nodes ?? [],
    edges: partial.edges ?? [],
    outputs: partial.outputs ?? {},
    environment: partial.environment,
    dependencies: partial.dependencies,
    parameters: partial.parameters,
  };
}

describe('BatchSampleSheetModal i18n', () => {
  beforeEach(() => {
    loggingMock.logError.mockReset();
  });

  it('renders CSV mapping and queue action from the active locale', async () => {
    const { default: BatchSampleSheetModal } = await import('../components/modals/BatchSampleSheetModal');
    const { setLanguage } = await import('../i18n');
    const onClose = vi.fn();
    const onSubmit = vi.fn<(runs: SampleSheetRun[]) => Promise<readonly string[]>>(async runs => runs.map(run => `run-${run.rowIndex}`));

    await setLanguage('es');

    render(
      <BatchSampleSheetModal
        workflow={workflow({
          parameters: [
            { name: 'genome', type: 'STRING', required: false },
          ],
          nodes: [
            node({
              id: 'align',
              type: 'bwa_align',
              ui: { title: 'Alinear' },
              params: { fastq_in: '', threads: 4 },
            }),
          ],
        })}
        onClose={onClose}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Lote desde hoja de muestras' })).toBeInTheDocument();
    expect(screen.getByText('Una ejecución por fila. Asigna columnas a parámetros de nodos; el resto se omite. CSV y TSV funcionan.')).toBeInTheDocument();
    expect(screen.getByText('Subir hoja de muestras')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Prefijo del nombre de ejecución')).toHaveValue('Muestra');

    fireEvent.change(screen.getByPlaceholderText(/muestra,fastq_in,threads/), {
      target: {
        value: 'sample,fastq_in,threads\nctrl_01,/data/c1.fastq.gz,8\nctrl_02,/data/c2.fastq.gz,16',
      },
    });

    expect(screen.getByText('2 filas, 3 columnas (CSV)')).toBeInTheDocument();
    expect(screen.getByText('Mapeo de columnas')).toBeInTheDocument();
    expect(screen.getByText('Vista previa (2 de 2)')).toBeInTheDocument();
    expect(screen.getByText('ctrl_01')).toBeInTheDocument();
    expect(screen.getByText('ctrl_02')).toBeInTheDocument();
    expect(screen.getAllByText('Omitir').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Usar como nombre de ejecución').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('option', { name: 'Parámetro de flujo de trabajo -> genome' })).toHaveLength(3);
    expect(screen.queryAllByRole('option', { name: 'Parámetro de workflow -> genome' })).toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: /Encolar 2 ejecuciones/ }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    const submittedRuns = onSubmit.mock.calls[0][0];
    expect(submittedRuns).toHaveLength(2);
    expect(submittedRuns[0].name).toBe('ctrl_01');
    expect(submittedRuns[0].workflow.name).toBe('ctrl_01');
    expect(submittedRuns[0].workflow.nodes[0].params.fastq_in).toBe('/data/c1.fastq.gz');
    expect(submittedRuns[0].workflow.nodes[0].params.threads).toBe(8);
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });

  it('localizes submit failures while logging the raw batch error', async () => {
    const { default: BatchSampleSheetModal } = await import('../components/modals/BatchSampleSheetModal');
    const { setLanguage } = await import('../i18n');
    const submitError = new Error('queue unavailable');

    await setLanguage('es');

    render(
      <BatchSampleSheetModal
        workflow={workflow({
          name: 'Batch workflow',
          nodes: [
            node({
              id: 'align',
              type: 'bwa_align',
              params: { fastq_in: '', threads: 4 },
            }),
          ],
        })}
        onClose={() => undefined}
        onSubmit={vi.fn().mockRejectedValueOnce(submitError)}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText(/muestra,fastq_in,threads/), {
      target: {
        value: 'sample,fastq_in,threads\nctrl_01,/data/c1.fastq.gz,8',
      },
    });
    fireEvent.click(screen.getByRole('button', { name: /Encolar 1 ejecución/ }));

    await waitFor(() => expect(screen.getByText('Lote de hoja de muestras fallido')).toBeInTheDocument());
    expect(screen.queryByText('queue unavailable')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('batchSampleSheet.submit', submitError);
  });

  it('maps declared workflow parameter columns to runtime overrides without replacing placeholders', async () => {
    const { default: BatchSampleSheetModal } = await import('../components/modals/BatchSampleSheetModal');
    const onClose = vi.fn();
    const onSubmit = vi.fn<(runs: SampleSheetRun[]) => Promise<readonly string[]>>(async runs => runs.map(run => `run-${run.rowIndex}`));

    render(
      <BatchSampleSheetModal
        workflow={workflow({
          name: 'Parameter batch',
          parameters: [
            { name: 'sample_id', type: 'STRING', required: true },
          ],
          nodes: [
            node({
              id: 'report',
              type: 'report_node',
              params: { sample: '{{sample_id}}', threads: 4 },
            }),
          ],
        })}
        onClose={onClose}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText(/sample,fastq_in,threads/), {
      target: {
        value: 'sample_id,threads\nS1,8',
      },
    });

    await waitFor(() => expect(screen.getByText('1 row, 2 columns (CSV)')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /Queue 1 run/ }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    const submittedRun = onSubmit.mock.calls[0][0][0];
    expect(submittedRun.parameters).toEqual({ sample_id: 'S1' });
    expect(submittedRun.workflow.nodes[0].params.sample).toBe('{{sample_id}}');
    expect(submittedRun.workflow.nodes[0].params.threads).toBe(8);
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });
});

describe('the machine of the rows', () => {
  const answered = vi.fn();
  const machineLine = () => screen.queryByText(/credits per hour|créditos por hora/)?.textContent;
  const RULE = 'also when you cancel. Looking for a machine is free.';

  async function open(language: string, rows: number, editorMode = true) {
    const { default: BatchSampleSheetModal } = await import('../components/modals/BatchSampleSheetModal');
    const { setLanguage } = await import('../i18n');
    const { forgetComputeTerms } = await import('../features/cloudRuns/computeRates');
    const { cloudConfigAtom, computeSpecAtom } = await import('../state/appAtoms');
    const store = createStore();
    forgetComputeTerms();
    answered.mockReset().mockImplementation(async () => Response.json({}));
    vi.stubGlobal('fetch', answered);
    await setLanguage(language);
    store.set(cloudConfigAtom, {
      editorMode, user: { id: 'u', name: 'A', email: 'a@example.test' }, team: { id: 't', name: 'A' },
      accountUrl: null, clerkPublishableKey: null, oauth: null,
    });
    store.set(computeSpecAtom, { kind: 'custom', vcpu: 2, ramGb: 16 });
    render(
      <Provider store={store}>
        <BatchSampleSheetModal
          workflow={workflow({ nodes: [node({ id: 'align', type: 'bwa_align', params: { threads: 4 } })] })}
          onClose={vi.fn()}
          onSubmit={vi.fn(async () => [])}
        />
      </Provider>,
    );
    fireEvent.change(document.querySelector('textarea')!, {
      target: { value: ['sample,threads', ...Array.from({ length: rows }, (_, index) => `s${index},${index}`)].join('\n') },
    });
    return { choose: (vcpu: number, ramGb: number) => act(() => store.set(computeSpecAtom, { kind: 'custom', vcpu, ramGb })) };
  }

  afterEach(async () => {
    vi.unstubAllGlobals();
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
  });

  it('says what one run and all of them cost per hour, and follows a change of the machine', async () => {
    const { choose } = await open('en', 3);
    const each = `For each run you pay by the second from the moment its machine has started until it is switched off, ${RULE}`;
    expect(machineLine()).toBe(`Machine for each run: 2 vCPU / 16 GB, 11 credits per hour. If all 3 run at once: 33 credits per hour. ${each}`);
    choose(8, 64);
    expect(machineLine()).toBe(`Machine for each run: 8 vCPU / 64 GB, 45 credits per hour. If all 3 run at once: 135 credits per hour. ${each}`);
  });

  it('says it in Spanish', async () => {
    await open('es', 3);
    expect(machineLine()).toBe('Máquina para cada ejecución: 2 vCPU / 16 GB, 11 créditos por hora. Si las 3 se ejecutan a la vez: 33 créditos por hora. '
      + 'Por cada ejecución pagas por segundo desde que su máquina ha arrancado hasta que se apaga, también si cancelas. Buscar una máquina es gratis.');
  });

  it('names one rate for one row, and none before the sheet has rows', async () => {
    await open('en', 1);
    expect(machineLine()).toBe('Machine for the run: 2 vCPU / 16 GB, 11 credits per hour. '
      + `You pay by the second from the moment your machine has started until it is switched off, ${RULE}`);
    fireEvent.change(document.querySelector('textarea')!, { target: { value: 'sample,threads' } });
    expect(machineLine()).toBeUndefined();
  });

  it('says nothing on the desktop, whose engine runs the sheet, and does not ask the website', async () => {
    await open('en', 3, false);
    expect(machineLine()).toBeUndefined();
    expect(answered).not.toHaveBeenCalled();
  });
});

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const apiMocks = {
  apiPost: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    statusText: string;
    body: unknown;

    constructor(message: string, status: number, statusText: string, body: unknown) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.statusText = statusText;
      this.body = body;
    }
  },
};

vi.mock('../api/client', () => apiMocks);

const dialogMocks = vi.hoisted(() => ({
  alertDialog: vi.fn(),
  toast: { show: vi.fn() },
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

const pngMetadataMocks = vi.hoisted(() => ({
  extractWorkflowFromPng: vi.fn(),
}));

vi.mock('../components/ui', () => dialogMocks);
vi.mock('../state/logging', () => loggingMock);
vi.mock('../utils/pngMetadata', () => pngMetadataMocks);

function workflowJson(name: string): string {
  return JSON.stringify({
    version: '2.0',
    app: 'BioNodulo',
    name,
    description: '',
    nodes: [],
    edges: [],
    outputs: {},
  });
}

describe('ImportModal i18n', () => {
  beforeEach(() => {
    apiMocks.apiPost.mockReset();
    dialogMocks.alertDialog.mockReset();
    dialogMocks.toast.show.mockReset();
    loggingMock.logError.mockReset();
    pngMetadataMocks.extractWorkflowFromPng.mockReset();
    pngMetadataMocks.extractWorkflowFromPng.mockReturnValue(undefined);
  });

  it('renders import chrome from the active locale and imports JSON workflows', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const { setLanguage } = await import('../i18n');
    const onImport = vi.fn<(workflow: Workflow) => void>();
    const onClose = vi.fn();

    await setLanguage('es');

    render(<ImportModal onImport={onImport} onClose={onClose} />);

    expect(screen.getByRole('dialog', { name: 'Importar flujo de trabajo' })).toBeInTheDocument();
    expect(screen.getByText('Importar flujo de trabajo')).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Importar workflow' })).not.toBeInTheDocument();
    expect(screen.queryByText('Importar workflow')).not.toBeInTheDocument();
    expect(screen.getByText(/Pega código de flujo de trabajo arriba/)).toBeInTheDocument();
    expect(screen.queryByText(/Pega código de workflow arriba/)).not.toBeInTheDocument();
    expect(screen.queryByText(/metadatos de workflow incrustados/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Importar' })).toBeDisabled();

    fireEvent.change(screen.getByPlaceholderText(/"version": "2.0"/), {
      target: { value: workflowJson('Imported workflow') },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Importar' }));

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));

    expect(onImport).toHaveBeenCalledTimes(1);
    expect(onImport.mock.calls[0][0].name).toBe('Imported workflow');
  });

  it('rejects JSON values that are not workflows without replacing the current graph', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const onImport = vi.fn();
    const onClose = vi.fn();
    render(<ImportModal onImport={onImport} onClose={onClose} />);
    fireEvent.change(screen.getByPlaceholderText(/"version": "2.0"/), {
      target: { value: '{"nodes":"missing graph","edges":[]}' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith('Could not parse the workflow.'));
    expect(onImport).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it.each([
    [{ nodes: [{ id: 'same', type: 'tool' }, { id: 'same', type: 'tool' }], edges: [] }, 'duplicate node IDs'],
    [{ nodes: [{ id: 'a', type: 'tool' }] }, 'no list of links'],
  ])('rejects %s (%s) before import', async (graph) => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const onImport = vi.fn();
    render(<ImportModal onImport={onImport} onClose={() => undefined} />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Workflow source' }), {
      target: { value: JSON.stringify(graph) },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith('Could not parse the workflow.'));
    expect(onImport).not.toHaveBeenCalled();
  });

  it.each([
    [[{ source: 'a', source_output: 'o', target: 'b', target_input: 'i' }], 'a flat link'],
    [[{ from: { node: 'a', output: 'o' }, to: { node: 'missing', input: 'i' } }], 'a dangling link'],
  ])('hands over a workflow with %s (%s), whose links are read when it opens', async edges => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const onImport = vi.fn();
    render(<ImportModal onImport={onImport} onClose={() => undefined} />);
    const graph = { nodes: [{ id: 'a', type: 'tool' }, { id: 'b', type: 'tool' }], edges };
    fireEvent.change(screen.getByRole('textbox', { name: 'Workflow source' }), { target: { value: JSON.stringify(graph) } });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(onImport).toHaveBeenCalledWith(graph));
    expect(dialogMocks.alertDialog).not.toHaveBeenCalled();
  });

  it('renders import format labels and placeholders from the active locale', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<ImportModal onImport={() => undefined} onClose={() => undefined} />);

    expect(screen.getByRole('button', { name: 'JSON de BioNodulo' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Snakemake' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Nextflow' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'CWL' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Galaxy (.ga)' })).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/"version": "2.0"/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Snakemake' }));
    expect(screen.getByPlaceholderText(/regla ejemplo/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Nextflow' }));
    expect(screen.getByPlaceholderText(/proceso alinear/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'CWL' }));
    expect(screen.getByPlaceholderText(/workflow\.cwl de una exportación/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Galaxy (.ga)' }));
    expect(screen.getByPlaceholderText(/"a_galaxy_workflow": "true"/)).toBeInTheDocument();
  });

  it('posts external workflow imports using the backend request contract', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const onImport = vi.fn<(workflow: Workflow) => void>();
    const onClose = vi.fn();
    const snakefile = 'rule fastqc:\n    shell: "fastqc reads.fastq"';
    const importedWorkflow = {
      version: '2.0',
      app: 'bionodulo',
      name: 'Imported Snakemake Workflow',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
    } as Workflow;
    apiMocks.apiPost.mockResolvedValueOnce({ workflow: importedWorkflow });

    render(<ImportModal onImport={onImport} onClose={onClose} />);
    fireEvent.click(screen.getByRole('button', { name: 'Snakemake' }));
    fireEvent.change(screen.getByPlaceholderText(/rule example/), {
      target: { value: snakefile },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));

    expect(apiMocks.apiPost).toHaveBeenCalledWith('/workflow/import', {
      source: 'snakemake',
      content: snakefile,
    });
    expect(onImport).toHaveBeenCalledWith(importedWorkflow);
  });

  it('keeps the backend structural-only warning visible after import', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const warning = 'Imported external workflow as a structural draft. Review and map each tool and input before running.';
    apiMocks.apiPost.mockResolvedValueOnce({
      workflow: JSON.parse(workflowJson('Structural draft')), warnings: [warning],
    });
    const onImport = vi.fn();
    const onClose = vi.fn();
    render(<ImportModal onImport={onImport} onClose={onClose} />);
    fireEvent.click(screen.getByRole('button', { name: 'Snakemake' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Workflow source' }), {
      target: { value: 'rule qc:\n  shell: "fastqc sample.fastq"' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(onImport).toHaveBeenCalledOnce());
    expect(onClose).toHaveBeenCalledOnce();
    expect(dialogMocks.toast.show).toHaveBeenCalledWith(expect.objectContaining({
      tone: 'warning', duration: 0, dismissible: true,
      title: 'Structural import — review before running', message: warning,
    }));
  });

  it('selects the converter for an uploaded workflow file', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    apiMocks.apiPost.mockResolvedValueOnce({ workflow: JSON.parse(workflowJson('From file')) });
    const onImport = vi.fn();
    render(<ImportModal onImport={onImport} onClose={() => undefined} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    const source = 'rule fastqc:\n    shell: "fastqc reads.fastq"';
    fireEvent.change(input, { target: { files: [new File([source], 'Snakefile.smk')] } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Snakemake' })).toHaveAttribute('aria-pressed', 'true'));
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Workflow source' })).toHaveValue(source));
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(apiMocks.apiPost).toHaveBeenCalledWith('/workflow/import', {
      source: 'snakemake', content: source,
    }));
    expect(onImport).toHaveBeenCalledWith(expect.objectContaining({ name: 'From file' }));
  });

  it('routes an exported CWL JSON bundle to the CWL converter', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const bundle = JSON.stringify({ 'workflow.cwl': 'class: Workflow', 'tools/step.cwl': 'class: CommandLineTool' });
    apiMocks.apiPost.mockResolvedValueOnce({ workflow: JSON.parse(workflowJson('CWL restored')) });
    const onImport = vi.fn();
    render(<ImportModal onImport={onImport} onClose={() => undefined} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File([bundle], 'Export example.cwl-bundle.json')] } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'CWL' })).toHaveAttribute('aria-pressed', 'true'));
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Workflow source' })).toHaveValue(bundle));
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(apiMocks.apiPost).toHaveBeenCalledWith('/workflow/import', {
      source: 'cwl', content: bundle,
    }));
    expect(onImport).toHaveBeenCalledWith(expect.objectContaining({ name: 'CWL restored' }));
  });

  it('opens with the format and text of a dropped file, which can still be changed', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    apiMocks.apiPost.mockResolvedValueOnce({ workflow: JSON.parse(workflowJson('From a drop')) });
    const onImport = vi.fn();
    render(<ImportModal onImport={onImport} onClose={() => undefined} draft={{ format: 'nextflow', source: 'process align {}' }} />);
    expect(screen.getByRole('button', { name: 'Nextflow' })).toHaveAttribute('aria-pressed', 'true');
    const text = screen.getByRole('textbox', { name: 'Workflow source' });
    expect(text).toHaveValue('process align {}');
    // Nothing is sent before Import is pressed.
    expect(apiMocks.apiPost).not.toHaveBeenCalled();
    fireEvent.change(text, { target: { value: 'process sort {}' } });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(onImport).toHaveBeenCalledWith(expect.objectContaining({ name: 'From a drop' })));
    expect(apiMocks.apiPost).toHaveBeenCalledWith('/workflow/import', { source: 'nextflow', content: 'process sort {}' });
  });

  it('takes the text of a file dropped while it is open, and keeps what is typed after that', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const props = { onImport: () => true, onClose: () => undefined };
    const { rerender } = render(<ImportModal {...props} />);
    const text = screen.getByRole('textbox', { name: 'Workflow source' });
    fireEvent.change(text, { target: { value: '{}' } });
    const draft = { format: 'snakemake' as const, source: 'rule all:' };
    rerender(<ImportModal {...props} draft={draft} />);
    expect(text).toHaveValue('rule all:');
    expect(screen.getByRole('button', { name: 'Snakemake' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.change(text, { target: { value: 'rule sort:' } });
    rerender(<ImportModal {...props} draft={draft} />);
    expect(text).toHaveValue('rule sort:');
  });

  it('logs a text file that cannot be read and keeps what it shows', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const failure = new DOMException('gone', 'NotFoundError');
    const read = vi.spyOn(FileReader.prototype, 'readAsText').mockImplementation(function (this: FileReader) {
      Object.defineProperty(this, 'error', { value: failure });
      queueMicrotask(() => this.onerror?.(new ProgressEvent('error') as ProgressEvent<FileReader>));
    });
    try {
      render(<ImportModal onImport={() => undefined} onClose={() => undefined} draft={{ format: 'json', source: 'kept' }} />);
      const input = document.querySelector('input[type="file"]') as HTMLInputElement;
      fireEvent.change(input, { target: { files: [new File(['x'], 'gone.json')] } });
      await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('importModal.textRead', failure));
      expect(screen.getByRole('textbox', { name: 'Workflow source' })).toHaveValue('kept');
    } finally {
      read.mockRestore();
    }
  });

  it('shows converter rejection details without falling back to JSON import', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const error = new apiMocks.ApiError('HTTP 400', 400, 'Bad Request', {
      detail: 'CWL bundle contains an unsafe tool path',
    });
    apiMocks.apiPost.mockRejectedValueOnce(error);
    const onImport = vi.fn();
    render(<ImportModal onImport={onImport} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'CWL' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Workflow source' }), {
      target: { value: workflowJson('Looks like JSON') },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith('CWL bundle contains an unsafe tool path'));
    expect(onImport).not.toHaveBeenCalled();
    expect(loggingMock.logError).toHaveBeenCalledWith('importModal.backendImport', error);
  });

  it('uses localized parse-format errors from the active locale', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const { setLanguage } = await import('../i18n');
    const converterError = new apiMocks.ApiError('converter unavailable', 503, 'Unavailable', null);

    await setLanguage('es');
    apiMocks.apiPost.mockRejectedValueOnce(converterError);

    render(<ImportModal onImport={() => undefined} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Snakemake' }));
    fireEvent.change(screen.getByPlaceholderText(/regla ejemplo/), {
      target: { value: 'not valid snakemake or json' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Importar' }));

    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith(
      'No se pudo analizar el flujo de trabajo. Asegúrate de que el formato sea correcto.',
    ));
    expect(loggingMock.logError).toHaveBeenCalledWith('importModal.backendImport', converterError);
    expect(dialogMocks.alertDialog).not.toHaveBeenCalledWith(
      'No se pudo analizar el workflow. Asegúrate de que el formato sea correcto.',
    );
  });

  it('uses localized PNG-without-workflow errors from the active locale', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<ImportModal onImport={() => undefined} onClose={() => undefined} />);
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File([new Uint8Array([0, 1, 2, 3])], 'thumbnail.png', { type: 'image/png' });

    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith({
      title: 'No se encontró ningún flujo de trabajo',
      message: 'Esta imagen no lleva ningún flujo de trabajo de BioNodulo. Exporta el flujo como Imagen para obtener una que lo lleve; un programa que vuelva a guardar la imagen puede quitarlo.',
    }));
    expect(dialogMocks.alertDialog).not.toHaveBeenCalledWith(expect.objectContaining({
      title: 'No se encontró ningún workflow',
    }));
    expect(loggingMock.logError).not.toHaveBeenCalled();
  });

  it('logs PNG workflow extraction failures while showing the generic alert', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const extractionError = new Error('bad png metadata');
    pngMetadataMocks.extractWorkflowFromPng.mockImplementationOnce(() => {
      throw extractionError;
    });

    render(<ImportModal onImport={() => undefined} onClose={() => undefined} />);
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File([new Uint8Array([0, 1, 2, 3])], 'workflow.png', { type: 'image/png' });

    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith({
      title: 'PNG read failed',
      message: 'Could not read the workflow PNG. Export the workflow again or import the JSON file instead.',
    }));
    expect(loggingMock.logError).toHaveBeenCalledWith('importModal.pngRead', extractionError);
  });

  it('localizes PNG workflow extraction failures from the active locale', async () => {
    const { default: ImportModal } = await import('../components/modals/ImportModal');
    const { setLanguage } = await import('../i18n');
    const extractionError = new Error('bad png metadata');
    pngMetadataMocks.extractWorkflowFromPng.mockImplementationOnce(() => {
      throw extractionError;
    });

    await setLanguage('es');

    render(<ImportModal onImport={() => undefined} onClose={() => undefined} />);
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File([new Uint8Array([0, 1, 2, 3])], 'workflow.png', { type: 'image/png' });

    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith({
      title: 'No se pudo leer el PNG',
      message: 'No se pudo leer el PNG del flujo de trabajo. Exporta el flujo de trabajo de nuevo o importa el archivo JSON.',
    }));
    expect(dialogMocks.alertDialog).not.toHaveBeenCalledWith(expect.objectContaining({
      message: 'bad png metadata',
    }));
    expect(loggingMock.logError).toHaveBeenCalledWith('importModal.pngRead', extractionError);
  });
});

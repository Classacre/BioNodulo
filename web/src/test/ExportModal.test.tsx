import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

const utilsMocks = vi.hoisted(() => ({
  saveToFile: vi.fn(),
}));

const thumbnailMocks = vi.hoisted(() => ({
  renderExportPicturePng: vi.fn(async () => 'data:image/png;base64,dGh1bWI='),
  appThumbnailTheme: vi.fn(() => ({ canvas: '#eef3f4', surface: '#ffffff', text: '#1d2930', muted: '#64748b', border: '#d9e1e5' })),
}));

const pngMetadataMocks = vi.hoisted(() => ({
  embedWorkflowInPngDataUrl: vi.fn(() => new Blob(['png'], { type: 'image/png' })),
}));

vi.mock('../utils', async importOriginal => {
  const actual = await importOriginal<typeof import('../utils')>();
  return {
    ...actual,
    saveToFile: utilsMocks.saveToFile,
  };
});

vi.mock('../utils/workflowPicture', () => thumbnailMocks);
vi.mock('../utils/pngMetadata', () => pngMetadataMocks);

function workflow(partial: Partial<Workflow> = {}): Workflow {
  return {
    version: '2.0',
    app: 'BioNodulo',
    name: partial.name ?? 'Export example',
    description: partial.description ?? '',
    nodes: partial.nodes ?? [],
    edges: partial.edges ?? [],
    outputs: partial.outputs ?? {},
    environment: partial.environment,
    dependencies: partial.dependencies,
  };
}

describe('ExportModal', () => {
  beforeEach(async () => {
    apiMocks.apiPost.mockReset();
    loggingMock.logError.mockReset();
    utilsMocks.saveToFile.mockReset();
    thumbnailMocks.renderExportPicturePng.mockClear();
    pngMetadataMocks.embedWorkflowInPngDataUrl.mockReset();
    pngMetadataMocks.embedWorkflowInPngDataUrl.mockReturnValue(new Blob(['png'], { type: 'image/png' }));
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:export');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('shows one tab per format and one download named after its file, in the active locale', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');
    apiMocks.apiPost.mockResolvedValue({ content: 'nextflow content' });

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);

    expect(screen.getByRole('dialog', { name: 'Exportar flujo de trabajo' })).toBeInTheDocument();
    const formats = screen.getByRole('tablist', { name: 'Formato de archivo' });
    expect(within(formats).getAllByRole('tab').map(tab => tab.textContent)).toEqual([
      'Imagen', 'JSON', 'Snakemake', 'Nextflow', 'CWL', 'Galaxy', 'Referencias',
    ]);
    expect(screen.getByRole('tab', { name: 'Imagen' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText(/lleva dentro el flujo completo/)).toBeInTheDocument();
    expect(screen.getByLabelText('Fondo transparente')).toBeInTheDocument();
    expect(screen.getByText('Resolución')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('img', { name: 'Vista previa de miniatura del flujo de trabajo' })).toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Descargar .png' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Cerrar' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    expect(await screen.findByRole('button', { name: 'Descargar .json' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Copiar al portapapeles' })).toBeInTheDocument();
    expect(screen.queryByRole('img')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Nextflow' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('nextflow content'));
    expect(screen.getByRole('button', { name: 'Descargar .zip' })).toBeEnabled();
    // Each tab has one primary button, the download.
    expect(document.querySelectorAll('.modal-footer .btn-primary')).toHaveLength(1);
  });

  it('uses the active locale for unnamed workflow download filenames', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    render(<ExportModal workflow={workflow({ name: '' })} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Descargar .json' }));

    expect(utilsMocks.saveToFile).toHaveBeenCalledWith(
      expect.stringContaining('"version": "2.0"'),
      'workflow-sin-titulo.json',
      'application/json',
    );
  });

  it('reports an export of the whole workflow, as JSON or inside the PNG, and no other download', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const exported = workflow();
    const onExported = vi.fn();
    apiMocks.apiPost.mockResolvedValue({ content: 'nextflow content' });
    render(<ExportModal workflow={exported} onExported={onExported} onClose={() => undefined} />);

    // The PNG carries the workflow, so the image can be imported again.
    const png = screen.getByRole('button', { name: 'Download .png' });
    await waitFor(() => expect(png).toBeEnabled());
    fireEvent.click(png);
    expect(onExported).toHaveBeenCalledExactlyOnceWith(exported);

    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Download .json' }));
    expect(utilsMocks.saveToFile).toHaveBeenCalledWith(expect.stringContaining('"version": "2.0"'), 'Export example.json', 'application/json');
    expect(onExported).toHaveBeenCalledTimes(2);

    // A converted pipeline is not the workflow itself.
    fireEvent.click(screen.getByRole('tab', { name: 'Nextflow' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('nextflow content'));
    fireEvent.click(screen.getByRole('button', { name: 'Download .zip' }));
    expect(onExported).toHaveBeenCalledTimes(2);
  });

  it('does not report an export when the workflow could not be put into the PNG, and logs why', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const onExported = vi.fn();
    const downloadError = new Error('metadata write failed');
    pngMetadataMocks.embedWorkflowInPngDataUrl.mockImplementationOnce(() => { throw downloadError; });
    render(<ExportModal workflow={workflow()} onExported={onExported} onClose={() => undefined} />);
    const png = screen.getByRole('button', { name: 'Download .png' });
    await waitFor(() => expect(png).toBeEnabled());
    fireEvent.click(png);
    expect(await screen.findByText('Could not embed workflow metadata in the PNG')).toBeInTheDocument();
    expect(screen.queryByText('metadata write failed')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('exportModal.downloadPng', downloadError);
    expect(onExported).not.toHaveBeenCalled();
  });

  it('localizes PNG thumbnail render failures', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const { setLanguage } = await import('../i18n');
    const error = new Error('Canvas 2D context unavailable');
    thumbnailMocks.renderExportPicturePng.mockRejectedValueOnce(error);
    await setLanguage('es');

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);

    await waitFor(() => {
      expect(screen.getByText('No se pudo renderizar la miniatura del flujo de trabajo')).toBeInTheDocument();
    });
    expect(screen.queryByText('Canvas 2D context unavailable')).not.toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('exportModal.generate', error);
    expect(screen.getByRole('button', { name: 'Descargar .png' })).toBeDisabled();
  });

  it('shows export API errors without generating fallback downloadable content', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const exportError = new apiMocks.ApiError('HTTP 500 Server Error (/api/workflow/export)', 500, 'Server Error', {
      detail: 'Converter for snakemake is unavailable',
    });
    apiMocks.apiPost.mockRejectedValueOnce(exportError);

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Snakemake' }));

    await waitFor(() => {
      expect(screen.getByText('Converter for snakemake is unavailable')).toBeInTheDocument();
    });
    expect(loggingMock.logError).toHaveBeenCalledWith('exportModal.generate', exportError);
    expect(screen.getByRole('button', { name: 'Download .zip' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Copy to Clipboard' })).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(/"version": "2.0"/)).not.toBeInTheDocument();
  });

  it('shows a conversion the server refuses with its reason and logs no error for it', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const refusal = new apiMocks.ApiError('HTTP 400 Bad Request (/api/workflow/export)', 400, 'Bad Request', {
      detail: "Cannot export to CWL: unsupported node type for 'FastQC' (fastqc).",
    });
    apiMocks.apiPost.mockRejectedValueOnce(refusal);

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'CWL' }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent("Cannot export to CWL: unsupported node type for 'FastQC' (fastqc).");
    });
    expect(loggingMock.logError).not.toHaveBeenCalled();
  });

  it('draws the picture in the colours of the palette shown, with the catalogue that names the nodes', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const objectInfo = { string_primitive: { id: 'string_primitive', display_name: 'String', category: 'utility' } };
    render(<ExportModal workflow={workflow()} objectInfo={objectInfo as never} onClose={() => undefined} />);
    await waitFor(() => expect(thumbnailMocks.renderExportPicturePng).toHaveBeenCalled());
    expect(thumbnailMocks.renderExportPicturePng).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({
      objectInfo,
      theme: { canvas: '#eef3f4', surface: '#ffffff', text: '#1d2930', muted: '#64748b', border: '#d9e1e5' },
    }));
  });

  it('says next to Resolution how many pixels the picture has, once it has loaded', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const { setLanguage } = await import('../i18n');
    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    // There before it has text, and it stays the same element: a live region is announced when its text changes.
    const size = screen.getByRole('status', { name: '' });
    expect(size.tagName).toBe('OUTPUT');
    expect(size).toBeEmptyDOMElement();
    const picture = await screen.findByRole('img');
    expect(size).toBeEmptyDOMElement();

    Object.defineProperties(picture, { naturalWidth: { value: 1987 }, naturalHeight: { value: 1242 } });
    fireEvent.load(picture);
    expect(size).toHaveTextContent(/^1987 × 1242 pixels$/);
    expect(document.querySelector('.export-options output')).toBe(size);
    // Its text is not part of the slider's name.
    const slider = screen.getByRole('slider', { name: 'Resolution 92%' });
    expect(size).toHaveAttribute('for', slider.id);
    await act(async () => { await setLanguage('es'); });
    expect(size).toHaveTextContent(/^1987 × 1242 píxeles$/);
  });

  it('shows the size of no picture but the one on screen', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    const output = () => document.querySelector('.export-options output');
    const load = async () => {
      const picture = await screen.findByRole('img');
      Object.defineProperties(picture, { naturalWidth: { value: 589 }, naturalHeight: { value: 368 } });
      fireEvent.load(picture);
    };
    await load();
    expect(output()).toHaveTextContent('589 × 368 pixels');

    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    await screen.findByRole('textbox');
    expect(output()).toBeNull();
    // Back on the tab it is empty until the picture has loaded again.
    fireEvent.click(screen.getByRole('tab', { name: 'Image' }));
    await screen.findByRole('img');
    expect(output()).toBeEmptyDOMElement();
    await load();
    expect(output()).toHaveTextContent('589 × 368 pixels');

    thumbnailMocks.renderExportPicturePng.mockRejectedValueOnce(new Error('no canvas'));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Transparent background' }));
    await screen.findByRole('alert');
    expect(output()).toBeEmptyDOMElement();
  });

  it('shows each file of a pipeline, and downloads them as one ZIP', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const files = { 'workflow.cwl': 'class: Workflow', 'tools/step.cwl': 'class: CommandLineTool', 'README.md': '# Start here' };
    apiMocks.apiPost.mockResolvedValueOnce({ format: 'cwl', content: files['workflow.cwl'], files, filename: 'wrong.zip' });
    const url = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:x');
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click(this: HTMLAnchorElement) { names.push(this.download); });
    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'CWL' }));
    expect(screen.getByText(/one tool for each step/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Content of workflow.cwl' })).toHaveValue('class: Workflow'));
    const choice = screen.getByRole('combobox', { name: 'File in the ZIP' });
    expect(within(choice).getAllByRole('option').map(option => option.textContent)).toEqual(Object.keys(files));
    fireEvent.change(choice, { target: { value: 'README.md' } });
    expect(screen.getByRole('textbox', { name: 'Content of README.md' })).toHaveValue('# Start here');
    fireEvent.click(screen.getByRole('button', { name: 'Download .zip' }));
    expect(names).toEqual(['Export example-cwl.zip']);
    expect(new TextDecoder().decode(await (url.mock.calls[0][0] as Blob).arrayBuffer())).toContain('Export example-cwl/tools/step.cwl');
    vi.restoreAllMocks();
  });

  it('ignores a stale export response after switching formats', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    let finishOld!: (value: { content: string }) => void;
    apiMocks.apiPost.mockReturnValueOnce(new Promise(resolve => { finishOld = resolve; }));
    apiMocks.apiPost.mockResolvedValueOnce({ content: 'new nextflow content' });
    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Snakemake' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Nextflow' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('new nextflow content'));
    await act(async () => { finishOld({ content: 'old snakemake content' }); });
    expect(screen.getByRole('textbox')).toHaveValue('new nextflow content');
    expect(screen.getByRole('button', { name: 'Download .zip' })).toBeEnabled();
  });

  it('renders the references tab and generates RIS automatically on open', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    const risContent = 'TY  - JOUR\nTI  - A genome-scan method\nER  - \n';
    apiMocks.apiPost.mockResolvedValueOnce({ format: 'ris', content: risContent });

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'References' }));

    await waitFor(() => expect(apiMocks.apiPost).toHaveBeenCalledWith('/workflow/export', {
      workflow: expect.objectContaining({ name: 'Export example' }),
      format: 'ris',
    }, { signal: expect.any(AbortSignal) }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(risContent));
    fireEvent.click(screen.getByRole('button', { name: 'Download .ris' }));

    expect(utilsMocks.saveToFile).toHaveBeenCalledWith(risContent, 'Export example.ris', 'application/x-research-info-systems');
  });

  it('regenerates references when the sub-format switches', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    apiMocks.apiPost
      .mockResolvedValueOnce({ format: 'ris', content: 'TY  - JOUR\n' })
      .mockResolvedValueOnce({ format: 'bibtex', content: '@misc{bionodulo_ab12cd34,\n}' })
      .mockResolvedValueOnce({ format: 'csv', content: 'node_id\n' });

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'References' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('TY  - JOUR\n'));

    fireEvent.click(screen.getByRole('radio', { name: 'BibTeX' }));
    await waitFor(() => expect(apiMocks.apiPost).toHaveBeenCalledWith('/workflow/export', { workflow: expect.anything(), format: 'bibtex' }, expect.anything()));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('@misc{bionodulo_ab12cd34,\n}'));
    expect(screen.getByRole('button', { name: 'Download .bib' })).toBeEnabled();

    fireEvent.click(screen.getByRole('radio', { name: 'CSV' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('node_id\n'));
    fireEvent.click(screen.getByRole('button', { name: 'Download .csv' }));

    expect(utilsMocks.saveToFile).toHaveBeenCalledWith('node_id\n', 'Export example.csv', 'text/csv');
  });

  it('shows a friendly empty state when the references export has no content', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    apiMocks.apiPost.mockResolvedValueOnce({ format: 'ris', content: '' });

    render(<ExportModal workflow={workflow()} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('tab', { name: 'References' }));

    await waitFor(() => {
      expect(screen.getByText('No references found: none of the nodes in this workflow declares citation metadata.')).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: 'Download .ris' })).toBeDisabled();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });
});

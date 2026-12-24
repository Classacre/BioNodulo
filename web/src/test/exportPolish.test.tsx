// The export dialog's panel: a refusal or an empty notice sits in a box and the
// panel has no resize grip over nothing, and the picture keeps its shape in it.
// The stylesheet is read as text (the test environment does not lay it out);
// the drawn sizes are measured in the browser spec cp-109-polish.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import postcss, { type Rule } from 'postcss';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const apiMocks = vi.hoisted(() => ({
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
}));
vi.mock('../api/client', () => apiMocks);

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../utils/workflowPicture', () => ({
  renderExportPicturePng: vi.fn(async () => 'data:image/png;base64,dGh1bWI='),
  appThumbnailTheme: vi.fn(() => ({ canvas: '#eef3f4', surface: '#ffffff', text: '#1d2930', muted: '#64748b', border: '#d9e1e5' })),
}));
const pngMetadataMocks = vi.hoisted(() => ({
  embedWorkflowInPngDataUrl: vi.fn(() => new Blob(['png'], { type: 'image/png' })),
}));
vi.mock('../utils/pngMetadata', () => pngMetadataMocks);

const workflow: Workflow = {
  version: '2.0', app: 'BioNodulo', name: 'Export example', description: '', nodes: [], edges: [], outputs: {},
};

const panel = () => document.getElementById('export-format-panel')!;

async function renderModal() {
  const { default: ExportModal } = await import('../components/modals/ExportModal');
  render(<ExportModal workflow={workflow} onClose={() => undefined} />);
}

describe('the export panel without anything to show', () => {
  beforeEach(async () => {
    apiMocks.apiPost.mockReset();
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:export');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('is still, with the refusal in a box, when the server refuses the conversion', async () => {
    apiMocks.apiPost.mockRejectedValueOnce(new apiMocks.ApiError('HTTP 400', 400, 'Bad Request', {
      detail: "Cannot export to CWL: unsupported node type for 'FastQC' (fastqc).",
    }));
    await renderModal();
    fireEvent.click(screen.getByRole('tab', { name: 'CWL' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Cannot export to CWL');
    expect(alert).toHaveClass('export-placeholder', 'export-placeholder-error');
    expect(panel()).toHaveClass('export-panel-still');
  });

  it('is still under the notice that no node declares a citation', async () => {
    apiMocks.apiPost.mockResolvedValueOnce({ format: 'ris', content: '' });
    await renderModal();
    fireEvent.click(screen.getByRole('tab', { name: 'References' }));

    await screen.findByText(/No references found/);
    expect(panel()).toHaveClass('export-panel-still');
  });

  it('keeps its grip while a picture or a text shows', async () => {
    apiMocks.apiPost.mockResolvedValue({ content: 'nextflow content' });
    await renderModal();
    // The frame takes the room, the picture its shape in it.
    expect((await screen.findByRole('img')).parentElement).toHaveClass('export-image-frame');
    expect(panel()).not.toHaveClass('export-panel-still');

    fireEvent.click(screen.getByRole('tab', { name: 'Nextflow' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('nextflow content'));
    expect(panel()).not.toHaveClass('export-panel-still');
  });

  it('keeps its grip, and a plain error line, when a download fails beside a picture', async () => {
    pngMetadataMocks.embedWorkflowInPngDataUrl.mockImplementationOnce(() => { throw new Error('no room for metadata'); });
    await renderModal();
    await screen.findByRole('img');
    fireEvent.click(screen.getByRole('button', { name: 'Download .png' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveClass('export-error');
    expect(alert).not.toHaveClass('export-placeholder');
    expect(screen.getByRole('img')).toBeInTheDocument();
    expect(panel()).not.toHaveClass('export-panel-still');
  });
});

const exportCss = readFileSync(resolve(__dirname, '../styles/ux/export.css'), 'utf8');
function declarationsOf(selector: string): Record<string, string> {
  const found: Record<string, string> = {};
  postcss.parse(exportCss).walkRules(rule => {
    if ((rule as Rule).selector !== selector) return;
    rule.walkDecls(decl => { found[decl.prop] = decl.value.replace(/\s+/g, ' '); });
  });
  return found;
}

describe('the export stylesheet', () => {
  it('takes the resize grip from a still panel', () => {
    expect(declarationsOf('.export-panel').resize).toBe('vertical');
    expect(declarationsOf('.export-panel-still').resize).toBe('none');
  });

  it('draws a refusal in a solid box in the danger colour', () => {
    const box = declarationsOf('.export-placeholder-error');
    expect(box.color).toBe('var(--danger)');
    expect(box['border-style']).toBe('solid');
    expect(box['border-color']).toContain('var(--danger)');
    // Both rules have one class: the box must come later to win the border and the colour.
    expect(exportCss.indexOf('.export-placeholder-error {')).toBeGreaterThan(exportCss.indexOf('.export-placeholder {'));
  });

  it('keeps the picture 8:5 and centred in what the panel has left, with no border or background of its own', () => {
    expect(declarationsOf('.export-image-frame')).toMatchObject({
      display: 'flex', flex: '1 1 0', 'align-items': 'center', 'justify-content': 'center', 'min-height': '0', 'container-type': 'size',
    });
    const image = declarationsOf('.export-image');
    expect(image).toMatchObject({ flex: 'none', width: 'min(100cqw, 160cqh)', 'aspect-ratio': '8 / 5' });
    expect(image).not.toHaveProperty('max-width');
    expect(image).not.toHaveProperty('border');
    expect(image).not.toHaveProperty('background-color');
    expect(declarationsOf('.export-image.transparent')['background-image']).toContain('linear-gradient');
  });
});

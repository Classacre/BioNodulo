import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

// A real 1x1 PNG, so the download goes through the real metadata embedder.
const ONE_PIXEL_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

const thumbnailMocks = vi.hoisted(() => ({
  renderWorkflowThumbnailPng: vi.fn(),
  appThumbnailTheme: vi.fn(() => ({ canvas: '#eef3f4', surface: '#ffffff', text: '#1d2930', muted: '#64748b', border: '#d9e1e5' })),
}));
vi.mock('../utils/workflowThumbnail', () => thumbnailMocks);

const utilsMocks = vi.hoisted(() => ({ saveToFile: vi.fn() }));
vi.mock('../utils', async importOriginal => ({
  ...(await importOriginal<typeof import('../utils')>()),
  saveToFile: utilsMocks.saveToFile,
}));

const loggingMock = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../state/logging', () => loggingMock);

const workflow: Workflow = {
  version: '2.0',
  app: 'BioNodulo',
  name: 'My QC flow',
  description: '',
  nodes: [],
  edges: [],
  groups: [],
  outputs: {},
};

function blobBytes(blob: Blob): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(blob);
  });
}

// The image tab is the one the dialog opens on, and the PNG it downloads is
// always a PNG with the workflow inside: there is no way to get text under an
// image name.
describe('PNG export', () => {
  let downloads: Array<{ blob: Blob; filename: string }>;
  let pendingBlob: Blob | null;

  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    downloads = [];
    pendingBlob = null;
    thumbnailMocks.renderWorkflowThumbnailPng.mockReset();
    thumbnailMocks.renderWorkflowThumbnailPng.mockResolvedValue(ONE_PIXEL_PNG);
    utilsMocks.saveToFile.mockReset();
    loggingMock.logError.mockReset();
    vi.spyOn(URL, 'createObjectURL').mockImplementation((blob: Blob | MediaSource) => {
      pendingBlob = blob as Blob;
      return 'blob:export';
    });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      if (pendingBlob) downloads.push({ blob: pendingBlob, filename: this.download });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders the image when the dialog opens, and downloads it as a real PNG', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    expect(screen.getByRole('tab', { name: 'Image' })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByRole('img', { name: 'Workflow thumbnail preview' })).toHaveAttribute('src', ONE_PIXEL_PNG);
    expect(thumbnailMocks.renderWorkflowThumbnailPng).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Download .png' }));

    expect(downloads).toHaveLength(1);
    expect(utilsMocks.saveToFile).not.toHaveBeenCalled();
    const [{ blob, filename }] = downloads;
    expect(filename).toBe('My QC flow.png');
    expect(blob.type).toBe('image/png');
    expect(Array.from((await blobBytes(blob)).slice(0, 4))).toEqual([0x89, 0x50, 0x4e, 0x47]);
  });

  it('has no "JSON only" box: JSON is a tab of its own with its own download, and the image tab still gives a PNG', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);
    expect(screen.queryByRole('checkbox', { name: /JSON only/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    expect(await screen.findByDisplayValue(/"name": "My QC flow"/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Download .json' }));
    expect(utilsMocks.saveToFile).toHaveBeenCalledWith(expect.stringContaining('"My QC flow"'), 'My QC flow.json', 'application/json');

    fireEvent.click(screen.getByRole('tab', { name: 'Image' }));
    expect(screen.queryByDisplayValue(/"name": "My QC flow"/)).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Download .png' }));
    await waitFor(() => expect(downloads).toHaveLength(1));
    expect(downloads[0].blob.type).toBe('image/png');
    expect(utilsMocks.saveToFile).toHaveBeenCalledTimes(1);
  });

  it('disables Download until the image exists, and while it is made again', async () => {
    let finishRender: (url: string) => void = () => undefined;
    thumbnailMocks.renderWorkflowThumbnailPng.mockImplementationOnce(() => new Promise<string>(resolve => { finishRender = resolve; }));
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    const download = screen.getByRole('button', { name: 'Download .png' });
    expect(download).toBeDisabled();
    expect(screen.getByText('Generating...')).toBeInTheDocument();
    await act(async () => { finishRender(ONE_PIXEL_PNG); });
    expect(download).toBeEnabled();

    thumbnailMocks.renderWorkflowThumbnailPng.mockImplementationOnce(() => new Promise<string>(resolve => { finishRender = resolve; }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Transparent background' }));
    // The last image stays on screen while the new one is made, but cannot be downloaded.
    expect(screen.getByRole('img', { name: 'Workflow thumbnail preview' })).toBeInTheDocument();
    expect(download).toBeDisabled();
    expect(thumbnailMocks.renderWorkflowThumbnailPng).toHaveBeenLastCalledWith(workflow, expect.objectContaining({ transparent: true, quality: 0.92 }));
    await act(async () => { finishRender(ONE_PIXEL_PNG); });
    expect(download).toBeEnabled();
  });

  it('downloads nothing and says so when the PNG cannot be rendered', async () => {
    const failure = new Error('canvas unavailable');
    thumbnailMocks.renderWorkflowThumbnailPng.mockRejectedValueOnce(failure);
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not render the workflow thumbnail');
    expect(loggingMock.logError).toHaveBeenCalledWith('exportModal.generate', failure);
    const download = screen.getByRole('button', { name: 'Download .png' });
    expect(download).toBeDisabled();
    fireEvent.click(download);
    expect(downloads).toHaveLength(0);
    expect(utilsMocks.saveToFile).not.toHaveBeenCalled();
  });
});

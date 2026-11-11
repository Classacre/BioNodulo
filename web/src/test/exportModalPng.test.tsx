import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

// A real 1x1 PNG, so the download goes through the real metadata embedder.
const ONE_PIXEL_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

const thumbnailMocks = vi.hoisted(() => ({
  renderWorkflowThumbnailPng: vi.fn(),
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

  it('downloads a real PNG after "JSON only" is ticked and unticked', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    const jsonOnly = screen.getByLabelText('JSON only (skip PNG wrapper)');
    fireEvent.click(jsonOnly);
    expect(await screen.findByDisplayValue(/"name": "My QC flow"/)).toBeInTheDocument();
    fireEvent.click(jsonOnly);

    // The JSON from the other mode is gone; the preview pane shows the PNG.
    expect(screen.queryByDisplayValue(/"name": "My QC flow"/)).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Download PNG' }));

    await waitFor(() => expect(downloads).toHaveLength(1));
    expect(utilsMocks.saveToFile).not.toHaveBeenCalled();
    const [{ blob, filename }] = downloads;
    expect(filename).toBe('My QC flow.png');
    expect(blob.type).toBe('image/png');
    expect(Array.from((await blobBytes(blob)).slice(0, 4))).toEqual([0x89, 0x50, 0x4e, 0x47]);
  });

  it('shows the JSON again when "JSON only" is ticked after a PNG was rendered', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    fireEvent.click(screen.getByRole('button', { name: 'Render thumbnail' }));
    expect(await screen.findByRole('button', { name: 'Download PNG' })).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('JSON only (skip PNG wrapper)'));

    expect(screen.queryByRole('img', { name: 'Workflow thumbnail preview' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(utilsMocks.saveToFile).toHaveBeenCalledWith(expect.stringContaining('"My QC flow"'), 'My QC flow.json', 'application/json');
  });

  it('disables Download while the PNG renders', async () => {
    let finishRender: (url: string) => void = () => undefined;
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);
    const jsonOnly = screen.getByLabelText('JSON only (skip PNG wrapper)');
    fireEvent.click(jsonOnly);
    thumbnailMocks.renderWorkflowThumbnailPng.mockImplementationOnce(() => new Promise<string>(resolve => { finishRender = resolve; }));
    fireEvent.click(jsonOnly);

    expect(screen.getByRole('button', { name: 'Generating...' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: /Download/ })).not.toBeInTheDocument();
    await act(async () => { finishRender(ONE_PIXEL_PNG); });
    expect(await screen.findByRole('button', { name: 'Download PNG' })).toBeEnabled();
  });

  it('renders before downloading when no preview is on screen', async () => {
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    fireEvent.click(screen.getByRole('button', { name: 'Download PNG' }));

    await waitFor(() => expect(downloads).toHaveLength(1));
    expect(thumbnailMocks.renderWorkflowThumbnailPng).toHaveBeenCalledTimes(1);
    expect(downloads[0].blob.type).toBe('image/png');
    expect(Array.from((await blobBytes(downloads[0].blob)).slice(0, 4))).toEqual([0x89, 0x50, 0x4e, 0x47]);
  });

  it('downloads nothing and says so when the PNG cannot be rendered', async () => {
    const failure = new Error('canvas unavailable');
    thumbnailMocks.renderWorkflowThumbnailPng.mockRejectedValueOnce(failure);
    const { default: ExportModal } = await import('../components/modals/ExportModal');
    render(<ExportModal workflow={workflow} onClose={() => undefined} />);

    fireEvent.click(screen.getByRole('button', { name: 'Download PNG' }));

    expect(await screen.findByText('Could not render the PNG, so nothing was downloaded')).toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('exportModal.renderPng', failure);
    expect(downloads).toHaveLength(0);
    expect(utilsMocks.saveToFile).not.toHaveBeenCalled();
  });
});

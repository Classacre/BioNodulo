// When the export dialog makes its content again, and what becomes of a render
// that something newer has overtaken.
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_EXPORT_OPTIONS, exportSpec, type ExportOptions, type ExportSpec } from '../features/export/exportSpecs';
import { useExportPreview } from '../features/export/useExportPreview';
import type { ObjectInfo, Workflow } from '../types';

const loggingMock = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../state/logging', () => loggingMock);

const workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Preview', edges: [],
  nodes: [{ id: 'a', type: 'tool', position: [0, 0], params: {} }],
} as unknown as Workflow;
const catalogue = (label: string): ObjectInfo => ({
  tool: { id: 'tool', display_name: label, category: 'utility', input_types: { required: { reads: { type: 'FASTQ' } } } },
}) as unknown as ObjectInfo;

interface Props { spec: ExportSpec; options: ExportOptions; objectInfo?: ObjectInfo }
const show = (initialProps: Props) => renderHook(
  ({ spec, options, objectInfo }: Props) => useExportPreview(spec, workflow, options, { objectInfo }), { initialProps });

beforeEach(() => { loggingMock.logError.mockReset(); });

describe('the node catalogue arriving while the dialog is open', () => {
  /** An entry of the dialog whose content is numbered by how often it was made. */
  function counted(id: 'image' | 'json' | 'snakemake') {
    const generate = vi.fn(async () => ({ kind: 'text' as const, text: `content ${generate.mock.calls.length}` }));
    return { spec: { ...exportSpec(id), generate } as ExportSpec, generate };
  }

  // The catalogue also says which inputs take a password.
  it.each(['image', 'json'] as const)('makes the %s again, once per catalogue', async id => {
    const { spec, generate } = counted(id);
    const props = { spec, options: DEFAULT_EXPORT_OPTIONS };
    const { result, rerender } = show(props);
    await waitFor(() => expect(result.current.content).toEqual({ kind: 'text', text: 'content 1' }));

    const loaded = catalogue('Tool');
    rerender({ ...props, objectInfo: loaded });
    // The picture on screen stays until the new one is there.
    expect(result.current).toMatchObject({ content: { text: 'content 1' }, generating: true });
    await waitFor(() => expect(result.current.content).toEqual({ kind: 'text', text: 'content 2' }));
    expect(generate).toHaveBeenLastCalledWith(workflow, DEFAULT_EXPORT_OPTIONS, expect.objectContaining({ objectInfo: loaded }));

    rerender({ ...props, objectInfo: loaded });
    await act(async () => {});
    expect(generate).toHaveBeenCalledTimes(2);
  });

  it('does not ask the server for a conversion again', async () => {
    const { spec, generate } = counted('snakemake');
    const props = { spec, options: DEFAULT_EXPORT_OPTIONS };
    const { result, rerender } = show(props);
    await waitFor(() => expect(result.current.generating).toBe(false));
    rerender({ ...props, objectInfo: catalogue('Tool') });
    await act(async () => {});
    expect(generate).toHaveBeenCalledTimes(1);
  });
});

describe('a picture that is no longer wanted', () => {
  let images: { onload: (() => void) | null }[];
  let encoded: string[];
  let canvases: number;

  beforeEach(() => {
    images = [];
    encoded = [];
    canvases = 0;
    vi.stubGlobal('Image', class {
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      src = '';
      constructor() { images.push(this); }
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => {
      canvases += 1;
      return { fillRect() {}, drawImage() {} } as never;
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockImplementation(function (this: HTMLCanvasElement) {
      encoded.push(`${this.width}x${this.height}`);
      return `data:image/png;base64,${encoded.length}`;
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });
  const load = (index: number) => act(async () => { images[index].onload!(); });

  it('is dropped before it is encoded when an option has changed since', async () => {
    const props = { spec: exportSpec('image'), objectInfo: catalogue('Tool') };
    const { result, rerender } = show({ ...props, options: DEFAULT_EXPORT_OPTIONS });
    rerender({ ...props, options: { ...DEFAULT_EXPORT_OPTIONS, quality: 0.8 } });
    rerender({ ...props, options: { ...DEFAULT_EXPORT_OPTIONS, quality: 0.5 } });
    expect(images).toHaveLength(3);

    await load(0);
    expect(result.current).toEqual({ content: null, generating: true, error: null });
    await load(2);
    await load(1);
    expect(canvases).toBe(1);
    expect(encoded).toEqual(['320x200']);
    expect(result.current).toEqual({ content: { kind: 'image', dataUrl: 'data:image/png;base64,1' }, generating: false, error: null });
    expect(loggingMock.logError).not.toHaveBeenCalled();
  });

  it('is dropped before it is encoded when the dialog has closed', async () => {
    const { unmount } = show({ spec: exportSpec('image'), options: DEFAULT_EXPORT_OPTIONS, objectInfo: catalogue('Tool') });
    unmount();
    await load(0);
    expect(canvases).toBe(0);
    expect(encoded).toEqual([]);
    expect(loggingMock.logError).not.toHaveBeenCalled();
  });
});

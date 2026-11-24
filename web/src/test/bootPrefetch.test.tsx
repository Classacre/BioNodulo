// The start-up asks for the node catalogue and /api/config while the App chunk
// downloads; the hooks take those requests over instead of sending their own.
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiGet } from '../api/client';

vi.mock('../api/client', () => ({ apiGet: vi.fn(), ApiError: class ApiError extends Error {} }));

const catalogue = {
  input_fastq: {
    name: 'input_fastq', display_name: 'Input FASTQ', category: 'Input',
    input: { required: { file_path: ['STRING', {}] } }, output: ['FASTQ_LIST'], output_name: ['reads'],
  },
};

function callsTo(path: string) {
  return vi.mocked(apiGet).mock.calls.filter(([requested]) => requested === path);
}

describe('start-up requests', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.mocked(apiGet).mockReset();
  });

  it('sends each request once, however often boot runs', async () => {
    vi.mocked(apiGet).mockImplementation(() => new Promise(() => undefined));
    const { boot } = await import('../boot');
    boot();
    boot();
    expect(callsTo('/object_info')).toHaveLength(1);
    expect(callsTo('/api/config')).toHaveLength(1);
    expect(callsTo('/api/config')[0][1]).toEqual({ anonymous: true });
  });

  it('hands the configuration request over once, then asks afresh', async () => {
    const config = { cloudMode: false, editorMode: false };
    vi.mocked(apiGet).mockResolvedValueOnce(catalogue).mockResolvedValueOnce(config).mockResolvedValueOnce({ ...config, fresh: true });
    const { boot, takeCloudConfigRequest } = await import('../boot');
    boot();
    await expect(takeCloudConfigRequest()).resolves.toBe(config);
    expect(callsTo('/api/config')).toHaveLength(1);
    await expect(takeCloudConfigRequest()).resolves.toEqual({ ...config, fresh: true });
    expect(callsTo('/api/config')).toHaveLength(2);
  });

  it('keeps a failed start-up request for the hook that takes it over', async () => {
    const offline = new Error('offline');
    vi.mocked(apiGet).mockRejectedValue(offline);
    const { boot, takeCloudConfigRequest } = await import('../boot');
    const { takeObjectInfoRequest } = await import('../api/objectInfoPrefetch');
    boot();
    await expect(takeObjectInfoRequest().response).rejects.toBe(offline);
    await expect(takeCloudConfigRequest()).rejects.toBe(offline);
  });

  it('lets the catalogue hook use the prefetched catalogue: one request, not two', async () => {
    vi.mocked(apiGet).mockResolvedValueOnce(catalogue);
    const { prefetchObjectInfo, objectInfoUrl } = await import('../api/objectInfoPrefetch');
    const { useObjectInfo } = await import('../hooks/data/useObjectInfo');
    prefetchObjectInfo();
    expect(callsTo(objectInfoUrl())).toHaveLength(1);
    const { result } = renderHook(() => useObjectInfo());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.objectInfo.input_fastq.return_names).toEqual(['reads']);
    expect(apiGet).toHaveBeenCalledTimes(1);

    // A retry reads the catalogue afresh.
    vi.mocked(apiGet).mockResolvedValueOnce(catalogue);
    await act(async () => { await result.current.refresh(); });
    expect(callsTo(objectInfoUrl())).toHaveLength(2);
  });

  it('aborts the prefetched catalogue request when the hook goes away', async () => {
    vi.mocked(apiGet).mockImplementation(() => new Promise(() => undefined));
    const { prefetchObjectInfo } = await import('../api/objectInfoPrefetch');
    const { useObjectInfo } = await import('../hooks/data/useObjectInfo');
    prefetchObjectInfo();
    const signal = vi.mocked(apiGet).mock.calls[0][1]?.signal;
    const { unmount } = renderHook(() => useObjectInfo());
    expect(signal?.aborted).toBe(false);
    unmount();
    expect(signal?.aborted).toBe(true);
    expect(apiGet).toHaveBeenCalledTimes(1);
  });
});

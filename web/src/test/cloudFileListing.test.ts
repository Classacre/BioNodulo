// The website answers the team's file list a page at a time: a page can come
// back short, or empty, while more remain. The editor follows the cursor.
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { CloudFile, CloudFilePage } from '@bionodulo/contract';
import { CLOUD_FILE_LIST_MAX, listCloudFiles } from '../api/cloudFileList';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';

const file = (index: number): CloudFile => ({
  key: `uploads/team/${index}__file.txt`, name: `file-${index}.txt`, size: index, runId: null, source: 'upload',
  updatedAt: new Date(Date.UTC(2026, 10, 1) + index * 1000).toISOString(), url: `https://storage.example.test/${index}`,
});

/** The website's pages, by the query that asks for each. */
function website(pages: Record<string, CloudFilePage>) {
  const fetchMock = vi.fn(async (url: string) => {
    const query = String(url).split('?')[1] ?? '';
    const page = pages[query];
    return page ? Response.json(page) : Response.json({ success: false, error: `no page for ${query}` }, { status: 400 });
  });
  vi.stubGlobal('fetch', fetchMock);
  return () => fetchMock.mock.calls.map(([url]) => String(url));
}

afterEach(() => {
  vi.unstubAllGlobals();
  installMcpRuntime(undefined);
});

describe('the team\'s cloud files', () => {
  it('are one request when the list fits in one page', async () => {
    const asked = website({ '': { success: true, data: [file(2), file(1)], truncated: false, nextCursor: null } });
    await expect(listCloudFiles()).resolves.toEqual({ files: [file(2), file(1)], truncated: false });
    expect(asked()).toEqual(['/api/files']);
  });

  it('follow the cursor past short and empty pages, newest first', async () => {
    const asked = website({
      '': { success: true, data: [file(5), file(1)], truncated: true, nextCursor: 'c1' },
      [`cursor=c1&limit=${CLOUD_FILE_LIST_MAX - 2}`]: { success: true, data: [], truncated: true, nextCursor: 'c2' },
      [`cursor=c2&limit=${CLOUD_FILE_LIST_MAX - 2}`]: { success: true, data: [file(3)], truncated: false, nextCursor: null },
    });
    await expect(listCloudFiles()).resolves.toEqual({ files: [file(5), file(3), file(1)], truncated: false });
    expect(asked()).toEqual([
      '/api/files', `/api/files?cursor=c1&limit=${CLOUD_FILE_LIST_MAX - 2}`, `/api/files?cursor=c2&limit=${CLOUD_FILE_LIST_MAX - 2}`,
    ]);
  });

  it('stop at the most one listing holds', async () => {
    const full = Array.from({ length: CLOUD_FILE_LIST_MAX - 1 }, (_, index) => file(index));
    const asked = website({
      '': { success: true, data: full, truncated: true, nextCursor: 'c1' },
      'cursor=c1&limit=1': { success: true, data: [file(CLOUD_FILE_LIST_MAX + 1), file(CLOUD_FILE_LIST_MAX + 2)], truncated: true, nextCursor: 'c2' },
    });
    const { files, truncated } = await listCloudFiles();
    expect(files).toHaveLength(CLOUD_FILE_LIST_MAX);
    expect(truncated).toBe(true);
    expect(asked()).toHaveLength(2);
  });

  it('say they were cut when the page bound stops them while the website has more', async () => {
    const pages: Record<string, CloudFilePage> = { '': { success: true, data: [file(0)], truncated: true, nextCursor: 'c1' } };
    for (let page = 1; page < 50; page += 1) {
      pages[`cursor=c${page}&limit=${CLOUD_FILE_LIST_MAX - 1}`] = { success: true, data: [], truncated: true, nextCursor: `c${page + 1}` };
    }
    const asked = website(pages);
    await expect(listCloudFiles()).resolves.toEqual({ files: [file(0)], truncated: true });
    expect(asked()).toHaveLength(50);
  });

  it('are whole when the last page that filled the listing said there is no more', async () => {
    const full = Array.from({ length: CLOUD_FILE_LIST_MAX }, (_, index) => file(index));
    website({ '': { success: true, data: full, truncated: false, nextCursor: null } });
    await expect(listCloudFiles()).resolves.toMatchObject({ truncated: false });
  });

  it('fail as a whole when a page is refused', async () => {
    website({ '': { success: true, data: [file(1)], truncated: true, nextCursor: 'gone' } });
    await expect(listCloudFiles()).rejects.toMatchObject({ status: 400 });
  });

  it('are paged through an MCP host the same way', async () => {
    const request = vi.fn(async (_surface: string, path: string) => Response.json(path === '/files'
      ? { success: true, data: [file(1)], truncated: true, nextCursor: 'c1' }
      : { success: true, data: [file(2)], truncated: false, nextCursor: null }));
    installMcpRuntime({ request } as unknown as McpCloudRuntime);
    await expect(listCloudFiles()).resolves.toEqual({ files: [file(2), file(1)], truncated: false });
    expect(request.mock.calls.map(([surface, path]) => [surface, path])).toEqual([
      ['website', '/files'], ['website', `/files?cursor=c1&limit=${CLOUD_FILE_LIST_MAX - 1}`],
    ]);
  });
});

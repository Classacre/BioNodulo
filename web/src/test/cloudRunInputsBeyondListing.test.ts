// A hosted-editor run takes uploads as its inputs, and each must be a verified
// upload of the team. The website's file listing holds at most 2,000 files,
// in storage key order, and upload keys start with a random id: a team with
// more uploads sees a random 2,000 of them. So the run asks the website about
// its own keys, and the listing is not the judge.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudFile } from '@bionodulo/contract';
import { verifyCloudUploads } from '../api/cloudFileList';
import { stageCloudRunInputs } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';
import type { Workflow } from '../types';

const TEAM = '7f1e2d3c-4b5a-4968-8776-655443322110';
const key = (n: number, name = `f${n}.fq`) => `uploads/${TEAM}/${n.toString(16).padStart(8, '0')}-0000-4000-8000-000000000000__${name}`;
const row = (k: string): CloudFile => ({
  key: k, name: k.split('__')[1], size: 10, updatedAt: '2026-12-01T00:00:00.000Z', source: 'upload', runId: null,
});

/** The person's verified upload: its key sorts after 2,000 others. */
const MINE = `uploads/${TEAM}/ffffffff-0000-4000-8000-000000000000__reads.fq`;
const OTHERS = Array.from({ length: 2000 }, (_, n) => key(n));

interface Asked { path: string; method: string; body?: { keys: string[] } }

/**
 * A website that pages GET /api/files like the real route (2,000 rows of
 * other uploads, then the person's) and answers POST /api/files/verify with
 * the keys it is given that it holds as verified. `verify` replaces that
 * answer, for a website without the route or one that fails.
 */
function website(verified: ReadonlySet<string>, verify?: () => Response) {
  const asked: Asked[] = [];
  const answer = (path: string, init: RequestInit = {}): Response => {
    const method = (init.method ?? 'GET').toUpperCase();
    const body = typeof init.body === 'string' ? JSON.parse(init.body) as { keys: string[] } : undefined;
    asked.push({ path, method, ...(body ? { body } : {}) });
    if (path.endsWith('/files/verify') && method === 'POST') {
      if (verify) return verify();
      return Response.json({ success: true, data: { keys: body!.keys.filter(k => verified.has(k)) } });
    }
    if (/\/files(\?|$)/.test(path)) {
      const cursor = new URLSearchParams(path.split('?')[1] ?? '').get('cursor');
      return cursor
        ? Response.json({ success: true, data: [row(MINE)], truncated: false, nextCursor: null })
        : Response.json({ success: true, data: OTHERS.map(row), truncated: true, nextCursor: 'c1' });
    }
    return Response.json({ success: false, error: `no route ${method} ${path}` }, { status: 404 });
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => answer(String(url), init)));
  return { asked, answer };
}

function workflowReading(...files: string[]): Workflow {
  return {
    id: 'wf', version: '2.0', app: 'bionodulo', name: 'w', description: '', edges: [], outputs: {},
    nodes: files.map((file, index) => ({ id: `reads_${index}`, type: 'input_file', position: [0, index * 100], params: { file } })),
  };
}

const stage = (workflow: Workflow) => stageCloudRunInputs(workflow, {}, { editorMode: true, objectInfo: {} });

beforeEach(async () => {
  await setLanguage('en');
});

afterEach(() => {
  vi.unstubAllGlobals();
  installMcpRuntime(undefined);
});

describe('a hosted run checks its inputs by key', () => {
  it('accepts a verified upload the listing does not reach, with one check and no listing', async () => {
    const { asked } = website(new Set([...OTHERS, MINE]));
    await expect(stage(workflowReading(MINE))).resolves.toEqual({
      artifacts: { [MINE]: { uploadKey: MINE, kind: 'file' } },
    });
    expect(asked).toEqual([{ path: '/api/files/verify', method: 'POST', body: { keys: [MINE] } }]);
  });

  it('still refuses a key the website does not confirm', async () => {
    website(new Set(OTHERS));
    await expect(stage(workflowReading(MINE))).rejects.toThrow(/'reads\.fq' in input_file, field File/);
  });

  it('asks once for a key two nodes name', async () => {
    const { asked } = website(new Set([MINE]));
    await expect(stage(workflowReading(MINE, MINE))).resolves.toEqual({
      artifacts: { [MINE]: { uploadKey: MINE, kind: 'file' } },
    });
    expect(asked.map(request => request.body?.keys)).toEqual([[MINE]]);
  });

  it('asks about at most 256 keys at a time', async () => {
    const keys = Array.from({ length: 300 }, (_, n) => key(n));
    const { asked } = website(new Set(keys));
    const staged = await stage(workflowReading(...keys));
    expect(Object.keys(staged?.artifacts ?? {})).toHaveLength(300);
    expect(asked.map(request => request.body?.keys.length)).toEqual([256, 44]);
    expect(asked.flatMap(request => request.body?.keys ?? [])).toEqual(keys);
  });

  it('refuses a value that cannot be an upload without asking', async () => {
    const { asked } = website(new Set([MINE]));
    await expect(stage(workflowReading('data/reads.fq'))).rejects.toThrow(/'data\/reads\.fq' in input_file, field File/);
    // A key longer than any the website stores is not sent either.
    const tooLong = `uploads/${TEAM}/${'x'.repeat(4096)}`;
    await expect(verifyCloudUploads(['data/reads.fq', tooLong, ''])).resolves.toEqual(new Set());
    expect(asked).toEqual([]);
  });

  it('answers only keys it asked about', async () => {
    const { asked } = website(new Set([MINE]), () => Response.json({ success: true, data: { keys: [MINE, OTHERS[0]] } }));
    await expect(verifyCloudUploads([MINE])).resolves.toEqual(new Set([MINE]));
    expect(asked).toHaveLength(1);
  });

  it('checks through the MCP host when the editor runs inside one', async () => {
    const { answer } = website(new Set([MINE]));
    const request = vi.fn(async (_surface: string, path: string, init?: RequestInit) => answer(path, init));
    installMcpRuntime({ request } as unknown as McpCloudRuntime);
    await expect(stage(workflowReading(MINE))).resolves.toEqual({
      artifacts: { [MINE]: { uploadKey: MINE, kind: 'file' } },
    });
    expect(request).toHaveBeenCalledExactlyOnceWith('website', '/files/verify', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ keys: [MINE] }),
    }));
  });
});

describe('a website without the check', () => {
  it('is answered through the listing when the route is not there (404)', async () => {
    const { asked } = website(new Set(), () => Response.json({ error: 'Not found' }, { status: 404 }));
    // The listing's first 2,000 rows are checked as before.
    await expect(stage(workflowReading(OTHERS[5]))).resolves.toEqual({
      artifacts: { [OTHERS[5]]: { uploadKey: OTHERS[5], kind: 'file' } },
    });
    expect(asked.map(request => `${request.method} ${request.path}`)).toEqual(['POST /api/files/verify', 'GET /api/files']);
    await expect(stage(workflowReading(MINE))).rejects.toThrow(/'reads\.fq' in input_file, field File/);
  });

  it('is answered through the listing when an MCP host does not know the route', async () => {
    const { answer } = website(new Set());
    const request = vi.fn(async (_surface: string, path: string, init?: RequestInit) => {
      if (path === '/files/verify') throw new Error('Unsupported editor operation');
      return answer(path, init);
    });
    installMcpRuntime({ request } as unknown as McpCloudRuntime);
    await expect(stage(workflowReading(OTHERS[7]))).resolves.toEqual({
      artifacts: { [OTHERS[7]]: { uploadKey: OTHERS[7], kind: 'file' } },
    });
    expect(request.mock.calls.map(([, path]) => path)).toEqual(['/files/verify', '/files']);
  });

  it.each([500, 503])('fails the run on any other refusal (%i), without the listing', async status => {
    const { asked } = website(new Set([MINE]), () => Response.json({ success: false, error: 'Could not reach file storage' }, { status }));
    await expect(stage(workflowReading(MINE))).rejects.toThrow('Could not reach file storage');
    expect(asked.map(request => request.path)).toEqual(['/api/files/verify']);
  });
});

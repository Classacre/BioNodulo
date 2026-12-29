// Every workflow file this build writes opens in the build people have
// installed as the desktop app (commit d5a2a8de), and they can add nodes and
// undo in it. That build keeps frames in a list beside the nodes, and its undo
// history reads workflow.groups without a default (fixtures/historyHookD5a2a8de.ts):
// a file without the list throws there on the first add of a node. This build
// takes an empty list away again when it reads the file.
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { roomContentId } from '../collab/yjsDoc';
import { normalizeWorkflow, workflowSaveKey } from '../features/workflow/openWorkflow';
import type { Workflow } from '../types';
import { extractWorkflowFromPng } from '../utils/pngMetadata';
import { readWorkflowFromHash } from '../utils/workflowShare';
import { signature, snapshot, useOwnedWorkflowHistory, type OldWorkflow } from './fixtures/historyHookD5a2a8de';

const apiMocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiPost: apiMocks.apiPost,
}));

const utilsMocks = vi.hoisted(() => ({ saveToFile: vi.fn() }));
vi.mock('../utils', async importOriginal => ({
  ...(await importOriginal<typeof import('../utils')>()),
  saveToFile: utilsMocks.saveToFile,
}));

const zipMocks = vi.hoisted(() => ({ zipArchive: vi.fn() }));
vi.mock('../utils/zipArchive', async importOriginal => ({
  ...(await importOriginal<typeof import('../utils/zipArchive')>()),
  zipArchive: zipMocks.zipArchive,
}));

const {
  DEFAULT_EXPORT_OPTIONS, downloadExport, downloadWorkflowJson, downloadWorkflowsArchive, exportSpec, workflowJson,
} = await import('../features/export/exportSpecs');
const { embedWorkflowInPng, embedWorkflowInPngDataUrl } = await import('../utils/pngMetadata');
const { buildShareUrl } = await import('../utils/workflowShare');

/**
 * How that build opens a file (d5a2a8de web/src/hooks/workflow/useWorkflow.ts
 * normalizeWorkflow, lines 88-96): the workflow as it is, with an id, nodes,
 * edges and parameters made sure of and no groups added. Its port-alias and
 * edge-id helpers are left out: they touch neither the list nor the nodes'
 * frames.
 */
function oldNormalize(file: Workflow): OldWorkflow {
  return {
    ...file,
    id: file.id || 'opened',
    nodes: Array.isArray(file.nodes) ? file.nodes.filter(n => n && typeof n.id === 'string') : [],
    edges: Array.isArray(file.edges) ? file.edges : [],
    parameters: Array.isArray(file.parameters) ? file.parameters : [],
  } as OldWorkflow;
}

// A real 1x1 PNG.
const ONE_PIXEL_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

function dataUrlBytes(dataUrl: string): Uint8Array {
  const binary = atob(dataUrl.slice(dataUrl.indexOf(',') + 1));
  return Uint8Array.from(binary, char => char.charCodeAt(0));
}

function blobBytes(blob: Blob): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(blob);
  });
}

/** Two tabs as this build holds them: one with a frame node, one opened from an older file that listed a group. */
const TABS: ReadonlyArray<readonly [string, Workflow]> = [
  ['a workflow with a frame', normalizeWorkflow({
    id: 'wf-frames', version: '2.0', app: 'bionodulo', name: 'Framed', description: '',
    nodes: [
      { id: 'qc', type: 'group', position: [-30, -56], params: {}, ui: { title: 'QC', width: 400, height: 300 } },
      { id: 'fastqc_1', type: 'fastqc', position: [0, 0], params: { threads: 2 }, parentId: 'qc' },
    ],
    edges: [], outputs: {}, parameters: [],
  })],
  ['a workflow converted from an older file', normalizeWorkflow({
    id: 'wf-older', version: '2.0', app: 'bionodulo', name: 'Older', description: '',
    nodes: [{ id: 'trim_1', type: 'trimmomatic', position: [40, 60], params: {} }],
    edges: [], outputs: {}, parameters: [],
    groups: [{ id: 'g1', name: 'Trim', position: [0, 0], width: 400, height: 300, color: '#f59e0b', collapsed: false }],
  } as Workflow)],
];

type Writer = (tab: Workflow) => Promise<unknown[]>;

let downloads: Blob[];

/** What each writer of a workflow file hands on, as the reader of the file gets it. */
const WRITERS: ReadonlyArray<readonly [string, Writer]> = [
  ['the JSON text', async tab => [JSON.parse(workflowJson(tab, {}))]],
  ['the JSON tab of the export dialog and its Copy button', async tab => {
    const content = await exportSpec('json').generate(tab, DEFAULT_EXPORT_OPTIONS);
    return [JSON.parse(content.kind === 'text' ? content.text : '')];
  }],
  ['the JSON download, Ctrl+S and keep mine as a copy', async tab => {
    utilsMocks.saveToFile.mockClear();
    downloadWorkflowJson(tab);
    return [JSON.parse(utilsMocks.saveToFile.mock.calls[0][0] as string)];
  }],
  ['several tabs saved as one ZIP', async tab => {
    zipMocks.zipArchive.mockClear();
    downloadWorkflowsArchive([tab, tab]);
    const [files] = zipMocks.zipArchive.mock.calls[0] as [Array<{ name: string; data: Uint8Array }>];
    return files.map(file => JSON.parse(new TextDecoder().decode(file.data)));
  }],
  ['a PNG with the workflow in it', async tab => [extractWorkflowFromPng(embedWorkflowInPng(dataUrlBytes(ONE_PIXEL_PNG), tab))]],
  ['the image export and a template card dragged as a PNG', async tab => {
    const direct = await blobBytes(embedWorkflowInPngDataUrl(ONE_PIXEL_PNG, tab));
    downloads = [];
    downloadExport(exportSpec('image'), { kind: 'image', dataUrl: ONE_PIXEL_PNG }, tab, DEFAULT_EXPORT_OPTIONS, {});
    const downloaded = await blobBytes(downloads[0]);
    return [extractWorkflowFromPng(direct), extractWorkflowFromPng(downloaded)];
  }],
  ['the Snakemake, Nextflow, CWL and Galaxy exports', async tab => {
    apiMocks.apiPost.mockClear();
    for (const id of ['snakemake', 'nextflow', 'cwl', 'galaxy'] as const) await exportSpec(id).generate(tab, DEFAULT_EXPORT_OPTIONS);
    expect(apiMocks.apiPost).toHaveBeenCalledTimes(4);
    return apiMocks.apiPost.mock.calls.map(([, body]) => (body as { workflow: unknown }).workflow);
  }],
  ['the share link', async tab => {
    const { url } = (await buildShareUrl(tab, {}, '/'))!;
    return [readWorkflowFromHash(url.slice(url.indexOf('#')))];
  }],
];

beforeEach(() => {
  apiMocks.apiPost.mockReset();
  apiMocks.apiPost.mockResolvedValue({ content: 'converted' });
  utilsMocks.saveToFile.mockReset();
  zipMocks.zipArchive.mockReset();
  zipMocks.zipArchive.mockReturnValue(new Uint8Array([0x50, 0x4b]));
  downloads = [];
  let pending: Blob | null = null;
  vi.spyOn(URL, 'createObjectURL').mockImplementation((blob: Blob | MediaSource) => {
    pending = blob as Blob;
    return 'blob:file';
  });
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {
    if (pending) downloads.push(pending);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('a workflow file this build writes, opened in the desktop build d5a2a8de', () => {
  describe.each(TABS)('%s', (_, tab) => {
    it('is a tab without the list here', () => {
      expect('groups' in tab).toBe(false);
    });

    it.each(WRITERS)('%s carries an empty list, and that build can take its undo snapshot', async (_writer, write) => {
      const read = await write(tab);
      expect(read.length).toBeGreaterThan(0);
      for (const file of read as Workflow[]) {
        expect(file).toBeTruthy();
        expect((file as OldWorkflow).groups).toEqual([]);
        expect(() => signature(snapshot(oldNormalize(file)))).not.toThrow();
      }
    });

    it.each(WRITERS)('%s reads back here as the tab it was written from', async (_writer, write) => {
      for (const file of await write(tab) as Workflow[]) {
        const reopened = normalizeWorkflow(file);
        expect('groups' in reopened).toBe(false);
        expect(roomContentId(reopened)).toBe(roomContentId(tab));
        expect(workflowSaveKey(reopened)).toBe(workflowSaveKey(tab));
      }
    });

    it('lets that build add a node to a JSON file, with an undo step', () => {
      const opened = oldNormalize(JSON.parse(workflowJson(tab, {})));
      const apply = vi.fn();
      const { result } = renderHook(() => useOwnedWorkflowHistory({
        owner: 'person', documentId: opened.id!, workflow: opened, getViewport: () => undefined, apply,
      }));
      const added = { id: 'added_1', type: 'fastqc', position: [600, 0] as [number, number], params: {} };
      act(() => {
        expect(result.current.commitPatch({ nodes: [...opened.nodes, added] })).toBe(true);
      });
      expect(apply).toHaveBeenCalledOnce();
      expect(apply.mock.calls[0][0].nodes.map((node: { id: string }) => node.id)).toContain('added_1');
      act(() => result.current.undo());
      expect(apply).toHaveBeenCalledTimes(2);
      expect(apply.mock.calls[1][0].nodes.map((node: { id: string }) => node.id)).not.toContain('added_1');
    });

    it('would break that build without the list (the defect the list prevents)', () => {
      const bare = oldNormalize(JSON.parse(JSON.stringify(tab)));
      expect(() => signature(snapshot(bare))).toThrow(TypeError);
    });
  });

  it('keeps a list a workflow still holds as it is', async () => {
    const listed = { id: 'g9', name: 'Kept', position: [0, 0] as [number, number], width: 10, height: 10, color: '#fff', collapsed: false };
    // A workflow that never passed the conversion; a tab of this build never holds one.
    const odd = { ...TABS[0][1], groups: [listed] } as Workflow;
    for (const [, write] of WRITERS) {
      for (const file of await write(odd) as OldWorkflow[]) expect(file.groups).toEqual([listed]);
    }
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const apiMocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiPost: apiMocks.apiPost,
}));

const thumbnailMocks = vi.hoisted(() => ({
  renderExportPicturePng: vi.fn(),
  appThumbnailTheme: vi.fn(() => ({ canvas: '#eef3f4', surface: '#ffffff', text: '#1d2930', muted: '#64748b', border: '#d9e1e5' })),
}));
vi.mock('../utils/workflowPicture', () => thumbnailMocks);

const utilsMocks = vi.hoisted(() => ({ saveToFile: vi.fn() }));
vi.mock('../utils', async importOriginal => ({
  ...(await importOriginal<typeof import('../utils')>()),
  saveToFile: utilsMocks.saveToFile,
}));

const {
  DEFAULT_EXPORT_OPTIONS, downloadExport, EXPORT_SPECS, downloadWorkflowJson, exportSpec, workflowJson,
} = await import('../features/export/exportSpecs');

const PIPELINES = ['snakemake', 'nextflow', 'cwl', 'galaxy'];

const fixture: Workflow = {
  id: 'wf-qc', version: '2.0', app: 'bionodulo', name: 'My QC flow', description: '',
  nodes: [{ id: 'fastqc_1', type: 'fastqc', position: [0, 0], params: { threads: 2 } }],
  edges: [], outputs: {}, parameters: [],
};

beforeEach(() => {
  apiMocks.apiPost.mockReset();
  apiMocks.apiPost.mockImplementation(async (_path: string, body: { format: string }) => ({
    content: `converted to ${body.format}`,
    ...(PIPELINES.includes(body.format) ? { files: { 'main.txt': `converted to ${body.format}`, 'envs/fastqc.yaml': 'channels:', 'README.md': '# Grüße' } } : {}),
  }));
  thumbnailMocks.renderExportPicturePng.mockReset();
  thumbnailMocks.renderExportPicturePng.mockResolvedValue('data:image/png;base64,iVBORw0KGgo=');
  utilsMocks.saveToFile.mockReset();
});

describe('export formats', () => {
  it('are the image, JSON, the four converters and the references, in that order', () => {
    expect(EXPORT_SPECS.map(spec => spec.id)).toEqual(['image', 'json', 'snakemake', 'nextflow', 'cwl', 'galaxy', 'references']);
  });

  it.each(EXPORT_SPECS.map(spec => [spec.id, spec] as const))('%s has a file ending, a type and content for a workflow', async (_, spec) => {
    expect(spec.extension(DEFAULT_EXPORT_OPTIONS)).toMatch(/^\.[a-z][\w.-]*$/);
    expect(spec.mime(DEFAULT_EXPORT_OPTIONS)).toMatch(/^[a-z]+\/[\w.+-]+$/);
    const content = await spec.generate(fixture, DEFAULT_EXPORT_OPTIONS);
    if (content.kind === 'image') expect(content.dataUrl).toMatch(/^data:image\/png;base64,.+/);
    else if (content.kind === 'files') expect(content.files.map(file => file.path)).toEqual(['main.txt', 'envs/fastqc.yaml', 'README.md']);
    else expect(content.text.length).toBeGreaterThan(0);
    expect(content.kind === 'files').toBe(PIPELINES.includes(spec.id));
  });

  it('send each converter its own format, and the references their sub-format', async () => {
    await exportSpec('cwl').generate(fixture, DEFAULT_EXPORT_OPTIONS);
    await exportSpec('references').generate(fixture, { ...DEFAULT_EXPORT_OPTIONS, references: 'bibtex' });
    expect(apiMocks.apiPost.mock.calls.map(([, body]) => body.format)).toEqual(['cwl', 'bibtex']);
    expect(exportSpec('references').extension({ ...DEFAULT_EXPORT_OPTIONS, references: 'csv' })).toBe('.csv');
    expect(exportSpec('references').mime({ ...DEFAULT_EXPORT_OPTIONS, references: 'csv' })).toBe('text/csv');
  });

  it('download a pipeline as one ZIP, its files in a folder of their own', async () => {
    const saved: Blob[] = [];
    vi.spyOn(URL, 'createObjectURL').mockImplementation(blob => { saved.push(blob as Blob); return 'blob:x'; });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    const named = { ...fixture, name: 'QC: a/b' };
    const spec = exportSpec('nextflow');
    const content = await spec.generate(named, DEFAULT_EXPORT_OPTIONS);
    expect(downloadExport(spec, content, named, DEFAULT_EXPORT_OPTIONS, {})).toBe('QC: a/b-nextflow.zip');
    expect(click).toHaveBeenCalledOnce();
    const text = new TextDecoder().decode(await saved[0].arrayBuffer());
    for (const path of ['QC- a-b-nextflow/main.txt', 'QC- a-b-nextflow/envs/fastqc.yaml', 'QC- a-b-nextflow/README.md', '# Grüße']) expect(text).toContain(path);
    vi.restoreAllMocks();
  });

  it('render the image with its options', async () => {
    await exportSpec('image').generate(fixture, { ...DEFAULT_EXPORT_OPTIONS, transparent: true, quality: 0.5 });
    expect(thumbnailMocks.renderExportPicturePng).toHaveBeenCalledWith(fixture, expect.objectContaining({ transparent: true, quality: 0.5 }));
  });

  it('mark the image and the JSON as the whole workflow, which can be opened again, and nothing else', () => {
    expect(EXPORT_SPECS.filter(spec => spec.wholeWorkflow).map(spec => spec.id)).toEqual(['image', 'json']);
  });

  it('save a copy as the same JSON file the export downloads', async () => {
    const json = await exportSpec('json').generate(fixture, DEFAULT_EXPORT_OPTIONS);
    expect(downloadWorkflowJson(fixture)).toEqual({ filename: 'My QC flow.json' });
    expect(utilsMocks.saveToFile).toHaveBeenCalledExactlyOnceWith(workflowJson(fixture, {}), 'My QC flow.json', 'application/json');
    expect(json).toEqual({ kind: 'text', text: workflowJson(fixture, {}) });
    // With an empty list of groups, which older desktop builds need in a file.
    expect(JSON.parse(workflowJson(fixture, {}))).toEqual({ ...fixture, groups: [] });
  });
});

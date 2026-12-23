// The files the editor sends to the cloud with a run, at every depth of
// subgraphs. The cases are the backend's own (tests/test_cloud_files.py reads
// them too): what its rule asks to be uploaded, the editor has to collect, or
// a person is told to upload a file the editor does not send.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudMissingFile } from '@bionodulo/contract';
import cases from '../../../tests/fixtures/cloud_file_cases.json';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';

const files = vi.hoisted(() => ({
  localFileSize: vi.fn(), localDirectorySize: vi.fn(),
  uploadWorkspaceFileToCloud: vi.fn(), uploadWorkspaceDirectoryToCloud: vi.fn(),
}));
const listing = vi.hoisted(() => ({ verifyCloudUploads: vi.fn() }));
const website = vi.hoisted(() => ({ submitCloudRun: vi.fn() }));
vi.mock('../api/cloudFiles', async original => ({ ...await original<typeof import('../api/cloudFiles')>(), ...files }));
vi.mock('../api/cloudFileList', async original => ({ ...await original<typeof import('../api/cloudFileList')>(), ...listing }));
vi.mock('../api/website', async original => ({ ...await original<typeof import('../api/website')>(), ...website }));

import { submitCloudRun } from '../api/runs';
import { stageCloudRunInputs } from '../features/runs/runSubmission';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { collectLocalInputArtifacts } from '../utils/workflowFiles';

const catalogue = normalizeObjectInfo(rawMetadata);

interface Case {
  name: string;
  workflow: Partial<Workflow>;
  parameters?: Record<string, unknown>;
  expected: CloudMissingFile[];
  editor_collects: string[];
}

function wf(nodes: unknown, edges: unknown[] = [], rest: Partial<Workflow> = {}): Workflow {
  // The backend also reads nodes stored as a map; an open workflow always holds a list.
  const list = Array.isArray(nodes) ? nodes : Object.entries(nodes as object).map(([id, node]) => ({ id, ...node }));
  return { version: '2.0', app: 'bionodulo', name: 'w', description: '', outputs: {}, ...rest, nodes: list as WorkflowNode[], edges: edges as WorkflowEdge[] };
}
const node = (id: string, type: string, params: Record<string, unknown> = {}, rest: object = {}) => ({ id, type, position: [0, 0], params, ...rest });
const input = (id: string, file: string, rest: object = {}) => node(id, 'input_file', { file }, rest);
const sub = (id: string, nodes: unknown[], title = id) => node(id, 'subgraph', { workflow: { nodes, edges: [] } }, { ui: { title } });
const edge = (from: string, output: string, to: string, port: string) => ({ id: `${from}-${to}`, from: { node: from, output }, to: { node: to, input: port } });
const collected = (workflow: Workflow, parameters: Record<string, unknown> = {}) => (
  collectLocalInputArtifacts(workflow, parameters, catalogue, { includeCloudUploads: true })
);

beforeEach(async () => {
  vi.clearAllMocks();
  await setLanguage('en');
});

describe('the files a cloud run needs', () => {
  it.each((cases as unknown as Case[]).map(entry => [entry.name, entry] as const))('%s', (_name, entry) => {
    const found = collected(wf(entry.workflow.nodes, entry.workflow.edges, { parameters: entry.workflow.parameters }), entry.parameters);
    const paths = found.map(artifact => artifact.path);

    // Never less than the rule asks to be uploaded ...
    expect(paths).toEqual(expect.arrayContaining(entry.expected.filter(file => file.whole_value).map(file => file.path)));
    // ... and nothing that no case expects.
    expect([...paths].sort()).toEqual([...entry.editor_collects].sort());
    for (const file of entry.expected) {
      if (file.whole_value) expect(found.find(artifact => artifact.path === file.path)?.kind, file.path).toBe(file.kind);
    }
  });

  it('keeps the value a step falls back on when a step that may fail feeds it', () => {
    const workflow = (meta?: object) => wf(
      [node('s', 'string_primitive', { value: 'x' }, meta ? { meta } : {}), input('reads', 'data/reads.fq')], [edge('s', 'value', 'reads', 'file')],
    );
    expect(collected(workflow())).toEqual([]);
    expect(collected(workflow({ continue_on_fail: true }))).toEqual([{ path: 'data/reads.fq', kind: 'file' }]);
  });

  it('counts an input whose deciding value still has to be filled in as shown', () => {
    const workflow = wf([node('table', 'humann_regroup_table', { grouping_type: '{{kind}}', custom: 'data/groups.tsv' })]);
    expect(collected(workflow).map(artifact => artifact.path)).toEqual(['data/groups.tsv']);
    expect(collected(workflow, { kind: 'large' })).toEqual([]);
  });

  it('says of a path whether only subgraphs name it, and takes the kind the top level gives it', () => {
    const either = (id: string) => node(id, 'bowtie2', { ref_file: 'data/genome' });
    expect(collected(wf([sub('sub', [either('map')])]))).toEqual([{ path: 'data/genome', kind: 'directory', nested: true }]);
    expect(collected(wf([sub('sub', [either('map'), input('a', 'data/genome')])]))).toEqual([{ path: 'data/genome', kind: 'file', nested: true }]);
    expect(collected(wf([sub('sub', [either('map')]), input('a', 'data/genome')]))).toEqual([{ path: 'data/genome', kind: 'file' }]);
    expect(() => collected(wf([either('map'), input('a', 'data/genome')]))).toThrow('both a file and a directory');
    expect(() => collected(wf([either('map'), node('b', 'input_fastq', { reads: ['data/genome'] })]))).toThrow('both a file and a directory');
  });

  it('keeps the kind of a typed run parameter whatever the input that reads it takes', () => {
    const workflow = wf([node('map', 'bowtie2', { ref_file: '{{genome}}' })], [], { parameters: [{ name: 'genome', type: 'FASTA' }] });
    expect(collected(workflow, { genome: 'data/genome.fa' })).toEqual([{ path: 'data/genome.fa', kind: 'file' }]);
  });
});

const UPLOAD = 'uploads/team/1a2b__reads.fq';

describe('staging a hosted run', () => {
  const stage = (workflow: Workflow) => stageCloudRunInputs(workflow, {}, { editorMode: true, objectInfo: catalogue });
  beforeEach(() => { listing.verifyCloudUploads.mockImplementation(async (keys: string[]) => new Set(keys.filter(key => key === UPLOAD))); });

  it('binds a verified upload inside two subgraphs', async () => {
    await expect(stage(wf([sub('outer', [sub('inner', [input('reads', UPLOAD)])])]))).resolves.toEqual({
      artifacts: { [UPLOAD]: { uploadKey: UPLOAD, kind: 'file' } },
    });
  });

  it('leaves a value inside a subgraph that is no verified upload to the website', async () => {
    const workflow = wf([sub('sub', [input('a', 'data/local.txt'), input('b', 'uploads/team/ffff__gone.fq')])]);
    await expect(stage(workflow)).resolves.toBeUndefined();
    await expect(stage(wf([...workflow.nodes, input('c', UPLOAD)]))).resolves.toEqual({
      artifacts: { [UPLOAD]: { uploadKey: UPLOAD, kind: 'file' } },
    });
  });

  it('refuses such a value of the top level and names the step and the field', async () => {
    const workflow = wf([input('a', 'data/local.txt', { ui: { title: 'Constructs' } }), input('b', UPLOAD)]);
    await expect(stage(workflow)).rejects.toThrow(
      "Nothing was started or charged. 'data/local.txt' in Constructs, field File. Upload the file in Files",
    );
  });

  it('names a run parameter no step reads by the parameter', async () => {
    const workflow = wf([], [], { parameters: [{ name: 'tiny_sam', type: 'SAM' }] });
    await expect(stageCloudRunInputs(workflow, { tiny_sam: 'data/a.sam' }, { editorMode: true, objectInfo: catalogue }))
      .rejects.toThrow("'data/a.sam' in Workflow parameters, field Tiny SAM");
  });

  it('binds an upload under the exact text of the step, which is what the worker replaces', async () => {
    await expect(stage(wf([input('a', ` ${UPLOAD}`)]))).resolves.toEqual({
      artifacts: { [` ${UPLOAD}`]: { uploadKey: UPLOAD, kind: 'file' } },
    });
  });
});

describe('staging a run of a desktop workflow', () => {
  const stage = (workflow: Workflow) => stageCloudRunInputs(workflow, {}, { editorMode: false, objectInfo: catalogue });
  beforeEach(() => {
    const sizeOf = async (path: string) => {
      if (path.includes('gone')) throw new Error(`no ${path}`);
      return 10;
    };
    files.localFileSize.mockImplementation(sizeOf);
    files.localDirectorySize.mockImplementation(sizeOf);
    files.uploadWorkspaceFileToCloud.mockImplementation(async (_path: string, name: string) => `uploads/team/1__${name}`);
  });

  it('uploads a file inside a subgraph and leaves out one that cannot be read', async () => {
    await expect(stage(wf([sub('sub', [input('a', 'data/reads.fq'), input('b', 'data/gone.fq')])]))).resolves.toEqual({
      artifacts: { 'data/reads.fq': { uploadKey: 'uploads/team/1__reads.fq', kind: 'file' } },
    });
    expect(files.uploadWorkspaceFileToCloud).toHaveBeenCalledExactlyOnceWith('data/reads.fq', 'reads.fq');
  });

  it('refuses a file of the top level that cannot be read before anything is uploaded', async () => {
    await expect(stage(wf([input('a', 'data/reads.fq'), input('b', 'data/gone.fq')]))).rejects.toThrow(
      "'data/gone.fq' in Input File, field File. Check that the file is still there",
    );
    expect(files.uploadWorkspaceFileToCloud).not.toHaveBeenCalled();
  });

  it('keeps what the scan of a folder says is wrong with it', async () => {
    await expect(stage(wf([node('a', 'input_directory', { directory: 'data/gone' })]))).rejects.toThrow(/run on this computer\. no data\/gone$/);
  });
});

describe('what staging leaves out is not called unstaged when the run is submitted', () => {
  it.each<[string, unknown[]]>([
    ['a muted step', [input('a', 'data/a.txt', { ui: { muted: true } })]],
    ['an old file_path behind a filled file', [node('a', 'input_file', { file: 'https://example.org/a.txt', file_path: 'data/old.txt' })]],
    ['a value inside a subgraph', [sub('sub', [input('a', 'data/a.txt')])]],
  ])('%s', async (_name, nodes) => {
    const workflow = wf(nodes);
    listing.verifyCloudUploads.mockResolvedValue(new Set());
    website.submitCloudRun.mockResolvedValue({ runId: 'run-1', status: 'queued' });

    const inputs = await stageCloudRunInputs(workflow, {}, { editorMode: true, objectInfo: catalogue });
    expect(inputs).toBeUndefined();
    await submitCloudRun(workflow, { inputs }, { ensureOwner: () => {}, persist: async () => ({ id: 'row' }) });
    expect(website.submitCloudRun).toHaveBeenCalledOnce();
  });
});

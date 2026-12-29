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
const dialogs = vi.hoisted(() => ({ confirmDialog: vi.fn() }));
const engine = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/cloudFiles', async original => ({ ...await original<typeof import('../api/cloudFiles')>(), ...files }));
vi.mock('../api/cloudFileList', async original => ({ ...await original<typeof import('../api/cloudFileList')>(), ...listing }));
vi.mock('../api/website', async original => ({ ...await original<typeof import('../api/website')>(), ...website }));

vi.mock('../state/dialogs', async original => ({ ...await original<typeof import('../state/dialogs')>(), ...dialogs }));
vi.mock('../api/client', async original => ({ ...await original<typeof import('../api/client')>(), ...engine }));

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
  dialogs.confirmDialog.mockResolvedValue(true);
  engine.apiPost.mockResolvedValue({});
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
    expect(collected(wf([sub('sub', [either('map')])]))).toEqual([{ path: 'data/genome', kind: 'directory', nested: true, either: true }]);
    expect(collected(wf([sub('sub', [either('map'), input('a', 'data/genome')])]))).toEqual([{ path: 'data/genome', kind: 'file', nested: true }]);
    expect(collected(wf([sub('sub', [either('map')]), input('a', 'data/genome')]))).toEqual([{ path: 'data/genome', kind: 'file' }]);
  });

  it('lets a place that takes only one kind decide for a field that takes a file or a folder, whichever comes first', () => {
    const map = node('map', 'bowtie2', { ref_file: 'data/genome' });
    const file = input('a', 'data/genome');
    const folder = node('b', 'input_directory', { directory: 'data/genome' });
    expect(collected(wf([map]))).toEqual([{ path: 'data/genome', kind: 'directory', either: true }]);
    for (const nodes of [[map, file], [file, map], [map, sub('sub', [file])], [sub('sub', [file]), map]]) {
      expect(collected(wf(nodes))).toEqual([{ path: 'data/genome', kind: 'file' }]);
    }
    for (const nodes of [[map, folder], [folder, map]]) {
      expect(collected(wf(nodes))).toEqual([{ path: 'data/genome', kind: 'directory' }]);
    }
    expect(() => collected(wf([file, folder]))).toThrow('both a file and a directory');
    expect(() => collected(wf([folder, map, node('c', 'input_fastq', { reads: ['data/genome'] })]))).toThrow('both a file and a directory');
  });

  it('never lets a word with a dot refuse a run, and does send a list file by its plain name', () => {
    const list = (value: string) => collected(wf([node('map', 'chromap', { barcode_whitelist: value })]));
    expect(list('N.meningitidis')).toEqual([{ path: 'N.meningitidis', kind: 'file', nested: true }]);
    expect(list('data/N.meningitidis')).toEqual([{ path: 'data/N.meningitidis', kind: 'file' }]);
    expect(list('NA12878')).toEqual([]);
    expect(list('GRCh38.13')).toEqual([]);
    expect(collected(wf([node('csq', 'bcftools_csq', { gff_annot: 'genes.gff3' })]))).toEqual([{ path: 'genes.gff3', kind: 'file' }]);
    // Named for certain elsewhere, it is a file like any other.
    expect(collected(wf([node('map', 'chromap', { barcode_whitelist: 'map.txt' }), input('a', 'map.txt')]))).toEqual([{ path: 'map.txt', kind: 'file' }]);
  });

  it('reads a run parameter of such a type by the same rule', () => {
    const workflow = wf([], [], { parameters: [{ name: 'genes', type: 'GFF3' }, { name: 'names', type: 'TXT' }] });
    expect(collected(workflow, { genes: 'data/genes', names: 'N.meningitidis' })).toEqual([
      { path: 'data/genes', kind: 'file' }, { path: 'N.meningitidis', kind: 'file', nested: true },
    ]);
    expect(collected(workflow, { genes: 'gtf22', names: 'NA12878' })).toEqual([]);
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

  it('sends an upload in a field that takes a file or a folder as a file, unless it is a .tar', async () => {
    const [genome, index] = ['uploads/t/1__genome.fa', 'uploads/t/1__index.tar'];
    listing.verifyCloudUploads.mockImplementation(async (keys: string[]) => new Set(keys));
    const map = (file: string) => node('map', 'bowtie2', { ref_file: file });
    await expect(stage(wf([map(genome)]))).resolves.toEqual({ artifacts: { [genome]: { uploadKey: genome, kind: 'file' } } });
    await expect(stage(wf([map(genome), input('a', genome)]))).resolves.toEqual({ artifacts: { [genome]: { uploadKey: genome, kind: 'file' } } });
    await expect(stage(wf([map(index)]))).resolves.toEqual({ artifacts: { [index]: { uploadKey: index, kind: 'directory' } } });
  });

  it('starts a run whose list input holds a word with a dot', async () => {
    await expect(stage(wf([node('map', 'chromap', { barcode_whitelist: 'N.meningitidis' })]))).resolves.toBeUndefined();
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

  it('sends one file in a field that takes a file or a folder as a file, and a folder as a folder', async () => {
    const index = new Set(['data/index']);
    files.localFileSize.mockImplementation(async (path: string) => {
      if (index.has(path) || path.includes('gone')) throw new Error(`no file ${path}`);
      return 10;
    });
    files.localDirectorySize.mockImplementation(async (path: string) => {
      if (!index.has(path)) throw new Error(`no folder ${path}`);
      return 20;
    });
    files.uploadWorkspaceDirectoryToCloud.mockImplementation(async (_path: string, name: string) => `uploads/team/1__${name}.tar`);
    const map = (id: string, path: string) => node(id, 'bowtie2', { ref_file: path });

    await expect(stage(wf([map('a', 'data/genome.fa'), map('b', 'data/index')]))).resolves.toEqual({ artifacts: {
      'data/genome.fa': { uploadKey: 'uploads/team/1__genome.fa', kind: 'file' },
      'data/index': { uploadKey: 'uploads/team/1__index.tar', kind: 'directory' },
    } });
    expect(files.uploadWorkspaceFileToCloud).toHaveBeenCalledExactlyOnceWith('data/genome.fa', 'genome.fa');
    expect(files.uploadWorkspaceDirectoryToCloud).toHaveBeenCalledExactlyOnceWith('data/index', 'index');
    await expect(stage(wf([map('a', 'data/genome.fa'), input('i', 'data/genome.fa')]))).resolves.toEqual({ artifacts: {
      'data/genome.fa': { uploadKey: 'uploads/team/1__genome.fa', kind: 'file' },
    } });
    await expect(stage(wf([map('a', 'data/gone')]))).rejects.toThrow(/'data\/gone' in Bowtie2, field .*run on this computer\. no folder data\/gone$/);
  });

  it('starts a run whose list input holds a word with a dot, and sends the file when there is one', async () => {
    const list = (value: string) => wf([node('map', 'chromap', { barcode_whitelist: value })]);
    files.localFileSize.mockImplementation(async (path: string) => {
      if (path !== 'white.txt') throw new Error('no such file');
      return 10;
    });
    await expect(stage(list('N.meningitidis'))).resolves.toBeUndefined();
    await expect(stage(list('white.txt'))).resolves.toEqual({ artifacts: { 'white.txt': { uploadKey: 'uploads/team/1__white.txt', kind: 'file' } } });
  });

  it('keeps what the scan of a folder says is wrong with it', async () => {
    await expect(stage(wf([node('a', 'input_directory', { directory: 'data/gone' })]))).rejects.toThrow(/run on this computer\. no data\/gone$/);
  });

  it('names what the engine finds missing at every depth in one message, and says which no upload helps', async () => {
    const inner = { node: 'sub/x', titles: ['sub', 'Input File'], input: 'file', kind: 'file' } as const;
    engine.apiPost.mockResolvedValue({ preflight: { cloud_missing_files: [
      { ...inner, path: 'data/inner.fq', whole_value: true }, { ...inner, path: 'data/listed.fa', whole_value: false },
    ] } });
    const workflow = wf([input('a', 'data/gone.txt'), input('b', 'data/reads.fq')]);
    await expect(stage(workflow)).rejects.toThrow(
      /'data\/inner\.fq' in sub \/ Input File, .*; 'data\/gone\.txt' in Input File, .*run on this computer\. A file named inside a longer text cannot be sent to the cloud\. 'data\/listed\.fa'/,
    );
    expect(engine.apiPost).toHaveBeenCalledExactlyOnceWith('/workflow/validate', { workflow, cloud_run: { parameters: {}, uploaded: ['data/reads.fq'] } });
  });

  it('refuses a file that is named only inside a text, before it asks', async () => {
    engine.apiPost.mockResolvedValue({ preflight: { cloud_missing_files: [
      { node: 'stats', titles: ['Paired Stats'], input: 'values_a', path: 'data/a.tsv', kind: 'file', whole_value: false },
    ] } });
    const workflow = wf([node('stats', 'paired_stats', { values_a: 'data/a.tsv:score', values_b: '1, 2, 3' })]);
    await expect(stage(workflow)).rejects.toThrow(
      /^A file named inside a longer text cannot be sent to the cloud\. 'data\/a\.tsv' in Paired .*put nothing else in the field/,
    );
    expect(engine.apiPost).toHaveBeenCalledExactlyOnceWith('/workflow/validate', { workflow, cloud_run: { parameters: {}, uploaded: [] } });
    expect(files.localFileSize).not.toHaveBeenCalled();
    expect(dialogs.confirmDialog).not.toHaveBeenCalled();
  });

  it('refuses a folder inside a subgraph the run would lack, with what the scan says, before it asks', async () => {
    const lacking: CloudMissingFile[] = [
      { node: 'sub/a', titles: ['sub', 'Input Directory'], input: 'directory', path: 'data/gone', kind: 'directory', whole_value: true },
    ];
    engine.apiPost.mockResolvedValue({ preflight: { cloud_missing_files: lacking } });
    const workflow = wf([input('top', 'data/reads.fq'), sub('sub', [node('a', 'input_directory', { directory: 'data/gone' })])]);
    await expect(stage(workflow)).rejects.toThrow(/'data\/gone' in sub \/ .*run on this computer\. no data\/gone$/);
    expect(dialogs.confirmDialog).not.toHaveBeenCalled();
    expect(files.uploadWorkspaceFileToCloud).not.toHaveBeenCalled();
  });
});

describe('a file field that holds more than a path, in the hosted editor', () => {
  const hosted = (sequence: string) => stageCloudRunInputs(
    // A node saved before its metadata said where a file stands in a text.
    wf([node('rev', 'emboss_revseq', { sequence }, { node_info: { ...catalogue.emboss_revseq, files_in_text: undefined } })]), {},
    { editorMode: true, objectInfo: catalogue },
  );

  it('refuses the run and does not tell anyone to upload the file', async () => {
    listing.verifyCloudUploads.mockResolvedValue(new Set(['uploads/team/1__a.fa']));
    const refused = await hosted('uploads/team/1__a.fa:seq1[1:20]').catch((err: Error) => err.message);
    expect(refused).toMatch(/^A file named inside a longer text cannot be sent to the cloud\. .*a\.fa:seq1\[1:20\]' in /);
    expect(refused).not.toContain('Upload the file');
  });

  it('starts a run with a sequence of a database, and one with an upload', async () => {
    listing.verifyCloudUploads.mockResolvedValue(new Set(['uploads/team/1__a.fa']));
    await expect(hosted('embl:X12399')).resolves.toBeUndefined();
    await expect(hosted('uploads/team/1__a.fa')).resolves.toEqual({
      artifacts: { 'uploads/team/1__a.fa': { uploadKey: 'uploads/team/1__a.fa', kind: 'file' } },
    });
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

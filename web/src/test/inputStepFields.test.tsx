// The steps that bring a file in (the category "input") hold a path or an
// address of their own: it is a port and a field at once, on the node and in
// the inspector. The catalogue says which inputs these are, by category and
// type (tests/test_what_input_steps_bring_in.py), and the first case names
// every one of them.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { BioNodeActionsContext, type BioNodeActions } from '../components/canvas/bioNodeActions';
import { WORKSPACE_FILE_DRAG, WORKSPACE_FOLDER_DRAG } from '../components/canvas/FileParamControl';
import NodeWidgets from '../components/canvas/NodeWidgets';
import ParamControl from '../components/canvas/ParamControl';
import WorkspacePanel from '../components/panels/WorkspacePanel';
import InspectorParams, { type ParamLink } from '../features/inspector/InspectorParams';
import { publishEngineErrors } from '../features/issues/engineIssues';
import { checkGraph } from '../features/issues/graphChecks';
import { issueSourcesAtom } from '../features/issues/issuesStore';
import { fieldOf, typedValue } from '../features/modals/bulkParams';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import type { InputSpec, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { defaultsFor } from '../utils';
import { getInteractiveWidgetEntries, isInlineFileValueSpec, isInteractiveWidgetSpec, NODE_TEXT_LINE_H } from '../utils/nodeLayout';
import { partitionParams } from '../utils/paramVisibility';
import { collectLocalInputArtifacts } from '../utils/workflowFiles';
import { estimateNodeHeight } from '../utils/workflowThumbnail';
// Loaded here, where no case waits a limited time for them.
import '../components/canvas/WorkspaceFilePicker';
import '../api/cloudFileList';

const api = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...(await importOriginal<typeof import('../api/client')>()), apiGet: api.apiGet }));
const website = vi.hoisted(() => ({ listCloudFiles: vi.fn() }));
vi.mock('../api/cloudFileList', async importOriginal => ({ ...(await importOriginal<typeof import('../api/cloudFileList')>()), listCloudFiles: website.listCloudFiles }));

const catalogue = normalizeObjectInfo(rawMetadata);

/** Every input of an input step that names a file or a folder. */
const FIELDS: Record<string, string[]> = {
  cwl_file_input: ['file'],
  input_directory: ['directory'],
  input_fasta: ['reference'],
  input_fastq: ['reads'],
  input_file: ['file'],
  input_gff: ['annotation'],
  input_sample_sheet: ['sample_sheet'],
  input_vcf: ['vcf', 'vcf_index'],
};
const EACH = Object.entries(FIELDS).flatMap(([type, keys]) => keys.map(key => [type, key] as const));

const specOf = (type: string, key: string): InputSpec => {
  const inputs = catalogue[type].input_types;
  return (inputs?.required?.[key] ?? inputs?.optional?.[key])!;
};
const step = (id: string, type: string, params: Record<string, unknown> = {}): WorkflowNode => ({ id, type, position: [0, 0], params });
const link = (from: string, output: string, to: string, input: string): WorkflowEdge => (
  { id: `${from}-${to}`, from: { node: from, output }, to: { node: to, input } });
const wf = (nodes: WorkflowNode[], edges: WorkflowEdge[] = []) => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Inputs', nodes, edges }) as unknown as Workflow;

function drag(path: string, type = WORKSPACE_FILE_DRAG) {
  return { types: [type, 'text/plain'], getData: (asked: string) => (asked === type ? path : ''), dropEffect: 'none' };
}

/** The fields of a step on its body; `linked` are fed by a link. */
function body(type: string, params: Record<string, unknown>, linked: string[] = []) {
  const meta = catalogue[type];
  const setParam = vi.fn();
  render(
    <ReactFlowProvider>
      <BioNodeActionsContext.Provider value={{ setParam } as unknown as BioNodeActions}>
        <NodeWidgets nodeId="n" meta={meta} params={params} linked={linked}
          layers={partitionParams(meta, params, linked, 'compact')} expanded={undefined} />
      </BioNodeActionsContext.Provider>
    </ReactFlowProvider>,
  );
  return setParam;
}
const field = (key: string) => document.querySelector<HTMLElement>(`[data-widget="${key}"]`)!;
const textOf = (key: string) => field(key).querySelector<HTMLInputElement | HTMLTextAreaElement>('input, textarea')!;

/** The field of one input by itself, for what it commits. */
function control(type: string, key: string, value: unknown, variant: 'node' | 'inspector' = 'node') {
  const onCommit = vi.fn();
  const optional = Boolean(catalogue[type].input_types?.optional?.[key]);
  render(<ParamControl variant={variant} pKey={key} spec={specOf(type, key)} value={value} optional={optional} onCommit={onCommit} />);
  return { onCommit, text: document.querySelector<HTMLInputElement | HTMLTextAreaElement>('input, textarea')! };
}

beforeAll(() => setLanguage('en'));
beforeEach(() => {
  api.apiGet.mockResolvedValue({ path: '.', entries: [
    { name: 'a.fq', path: 'a.fq', type: 'file' }, { name: 'pod5', path: 'pod5', type: 'directory' },
  ] });
});
afterEach(() => {
  cleanup();
  getDefaultStore().set(cloudConfigAtom, null);
  vi.clearAllMocks();
});

describe('which inputs are a port and a field', () => {
  it('are the file and folder inputs of the input steps, and no other of the whole catalogue', () => {
    const found: Record<string, string[]> = {};
    for (const [id, meta] of Object.entries(catalogue)) {
      const inputs = Object.entries({ ...meta.input_types?.required, ...meta.input_types?.optional });
      const both = inputs.filter(([, spec]) => isInlineFileValueSpec(spec)).map(([key]) => key);
      if (both.length) found[id] = both;
      // Every other field is one a value is typed into.
      const extra = getInteractiveWidgetEntries(meta, {}).filter(({ spec }) => !isInteractiveWidgetSpec(spec)).map(({ key }) => key);
      expect(extra.filter(key => !both.includes(key)), id).toEqual([]);
    }
    expect(Object.keys(catalogue).length).toBeGreaterThan(1300);
    expect(found).toEqual(FIELDS);
  });
});

describe('the field of an input step', () => {
  it.each(EACH)('%s has one for %s on the node and in the inspector, with Browse', (type, key) => {
    const params = defaultsFor(catalogue[type]);
    body(type, params);
    expect(textOf(key)).toHaveValue('');
    expect(within(field(key)).getByRole('button', { name: /^Browse for / })).toHaveTextContent('Browse');
    cleanup();

    const onParam = vi.fn();
    render(<InspectorParams meta={catalogue[type]} params={params} links={new Map<string, ParamLink>()} kept={[]}
      onParam={onParam} onShowOnNode={() => {}} />);
    const row = document.querySelector<HTMLElement>(`[data-param="${key}"]`)!;
    expect(within(row).getByRole('button', { name: /^Browse for / })).toBeInTheDocument();
    const text = row.querySelector<HTMLInputElement | HTMLTextAreaElement>('input, textarea')!;
    fireEvent.focus(text);
    fireEvent.change(text, { target: { value: 'data/x.gz' } });
    fireEvent.blur(text);
    expect(onParam).toHaveBeenCalledExactlyOnceWith(key, type === 'input_fastq' ? ['data/x.gz'] : 'data/x.gz');
  });

  it('shows the address a template holds and commits another path in its place', () => {
    const { onCommit, text } = control('input_fasta', 'reference', 'https://example.org/genome.fa.gz');
    expect(text).toHaveValue('https://example.org/genome.fa.gz');
    fireEvent.change(text, { target: { value: '"C:\\data\\genome.fa"' } });
    fireEvent.blur(text);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('C:\\data\\genome.fa');
  });

  it('gives way to a link: the row says "linked", and the stored path stays for later', () => {
    const setParam = body('input_fasta', { reference: 'data/genome.fa' }, ['reference']);
    expect(field('reference')).toHaveTextContent('Referencelinked');
    expect(textOf('reference')).toBeNull();
    // The port row has the connection point; the field has none beside it.
    expect(field('reference').querySelector('.react-flow__handle')).toBeNull();
    expect(setParam).not.toHaveBeenCalled();
  });

  it('chooses a folder for Input Directory and takes a folder of the Files panel', async () => {
    const { onCommit } = control('input_directory', 'directory', '');
    fireEvent.click(screen.getByRole('button', { name: 'Browse for Directory' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a folder' });
    expect(await within(picker).findByRole('button', { name: 'a.fq' })).toBeDisabled();
    api.apiGet.mockResolvedValue({ path: 'pod5', entries: [] });
    fireEvent.click(within(picker).getByRole('button', { name: 'pod5' }));
    await within(picker).findByText('/pod5');
    fireEvent.click(within(picker).getByRole('button', { name: 'Use this folder' }));
    expect(onCommit).toHaveBeenLastCalledWith('pod5');

    fireEvent.drop(document.querySelector('.bio-file-field')!, { dataTransfer: drag('runs/day1', WORKSPACE_FOLDER_DRAG) });
    expect(onCommit).toHaveBeenLastCalledWith('runs/day1');
  });

  it('does not take a folder where a file is asked for', () => {
    const { onCommit } = control('input_fasta', 'reference', '');
    const target = document.querySelector('.bio-file-field')!;
    fireEvent.dragEnter(target, { dataTransfer: drag('runs/day1', WORKSPACE_FOLDER_DRAG) });
    expect(target).not.toHaveClass('is-drop-target');
    fireEvent.drop(target, { dataTransfer: drag('runs/day1', WORKSPACE_FOLDER_DRAG) });
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('does not take a file where a folder is asked for, and the canvas makes no step of it either', () => {
    const canvas = vi.fn();
    const { onCommit } = control('input_directory', 'directory', '');
    const target = document.querySelector('.bio-file-field')!;
    document.body.addEventListener('dragover', canvas);
    expect(fireEvent.dragOver(target, { dataTransfer: drag('reads/a.fq') })).toBe(true);
    document.body.removeEventListener('dragover', canvas);
    expect(canvas).not.toHaveBeenCalled();
    expect(target).not.toHaveClass('is-drop-target');
    fireEvent.drop(target, { dataTransfer: drag('reads/a.fq') });
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('takes the row of an uploaded .tar in the cloud editor', () => {
    getDefaultStore().set(cloudConfigAtom, { editorMode: true } as CloudConfig);
    const { onCommit } = control('input_directory', 'directory', '');
    fireEvent.drop(document.querySelector('.bio-file-field')!, { dataTransfer: drag('uploads/team/pod5.tar') });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('uploads/team/pod5.tar');
  });

  it('offers the packed folders among the uploads in the cloud editor, which has no folders', async () => {
    getDefaultStore().set(cloudConfigAtom, { editorMode: true } as CloudConfig);
    const upload = (name: string) => ({ key: `uploads/team/${name}`, name, size: 1, updatedAt: '', url: '' });
    website.listCloudFiles.mockResolvedValue({ files: [upload('pod5.tar'), upload('reads.fq')], truncated: false });
    const { onCommit } = control('input_directory', 'directory', '');
    fireEvent.click(screen.getByRole('button', { name: 'Browse for Directory' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a folder' });
    fireEvent.click(await within(picker).findByRole('button', { name: 'pod5.tar' }));
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('uploads/team/pod5.tar');
    cleanup();

    website.listCloudFiles.mockResolvedValue({ files: [upload('reads.fq')], truncated: false });
    control('input_directory', 'directory', '');
    fireEvent.click(screen.getByRole('button', { name: 'Browse for Directory' }));
    const empty = await screen.findByRole('dialog', { name: 'Choose a folder' });
    await within(empty).findByText(/as a \.tar file/);
    expect(within(empty).queryByRole('button', { name: 'reads.fq' })).toBeNull();
  });
});

describe('several files', () => {
  const dropOn = (path: string) => act(() => {
    fireEvent.drop(document.querySelector('.bio-file-field')!, { dataTransfer: drag(path) });
  });

  it.each(['node', 'inspector'] as const)('stand one on each line and are stored as a list (%s)', variant => {
    const { onCommit, text } = control('input_fastq', 'reads', ['https://x.org/R1.fq.gz', 'my reads/R2, b.fq'], variant);
    expect(text).toHaveValue('https://x.org/R1.fq.gz\nmy reads/R2, b.fq');
    fireEvent.change(text, { target: { value: '"C:\\my reads\\R1.fq"\n\n  data/R2.fq \n' } });
    fireEvent.blur(text);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(['C:\\my reads\\R1.fq', 'data/R2.fq']);
    expect(text).toHaveValue('C:\\my reads\\R1.fq\ndata/R2.fq');
  });

  it('keeps one path a list, shown as it is, and an emptied field is empty', () => {
    const { onCommit, text } = control('input_fastq', 'reads', ['my reads/R1.fq']);
    expect(text).toHaveValue('my reads/R1.fq');
    fireEvent.focus(text);
    fireEvent.blur(text);
    expect(onCommit).not.toHaveBeenCalled();
    fireEvent.change(text, { target: { value: ' \n' } });
    fireEvent.blur(text);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('');
    expect(text).toBeInvalid();
  });

  it('shows a text an older version stored, and Browse and a drop add its mate', async () => {
    const { onCommit, text } = control('input_fastq', 'reads', 'data/R1.fq');
    expect(text).toHaveValue('data/R1.fq');
    fireEvent.click(screen.getByRole('button', { name: 'Browse for Reads' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
    fireEvent.click(await within(picker).findByRole('button', { name: 'a.fq' }));
    expect(onCommit).toHaveBeenLastCalledWith(['data/R1.fq', 'a.fq']);
    expect(text).toHaveValue('data/R1.fq\na.fq');
    // The step takes one file or a pair: a third one begins the next pair.
    dropOn('data/S1.fq');
    expect(onCommit).toHaveBeenLastCalledWith(['data/S1.fq']);
    dropOn('data/S2.fq');
    expect(onCommit).toHaveBeenLastCalledWith(['data/S1.fq', 'data/S2.fq']);
  });

  it.each([
    [['https://x.org/R1.fq.gz', 'https://x.org/R2.fq.gz']],
    [['https://x.org/single.fq.gz']],
  ])('puts own reads in the place of the example of a template (%s)', example => {
    const { onCommit } = control('input_fastq', 'reads', example);
    dropOn('data/R1.fq');
    expect(onCommit).toHaveBeenLastCalledWith(['data/R1.fq']);
    dropOn('data/R2.fq');
    expect(onCommit).toHaveBeenLastCalledWith(['data/R1.fq', 'data/R2.fq']);
  });

  it('only adds where the step takes any number of files', () => {
    const onCommit = vi.fn();
    const spec = { ...specOf('input_fastq', 'reads'), type: 'FILE_LIST' };
    render(<ParamControl variant="node" pKey="files" spec={spec} value={['https://x.org/a', 'b']} optional={false} onCommit={onCommit} />);
    dropOn('c');
    expect(onCommit).toHaveBeenLastCalledWith(['https://x.org/a', 'b', 'c']);
  });

  it('adds to what was typed and not yet committed, and never the same file twice', () => {
    const { onCommit, text } = control('input_fastq', 'reads', '');
    fireEvent.change(text, { target: { value: 'data/R1.fq\n' } });
    dropOn('data/R2.fq');
    expect(onCommit).toHaveBeenLastCalledWith(['data/R1.fq', 'data/R2.fq']);
    dropOn('data/R1.fq');
    expect(text).toHaveValue('data/R1.fq\ndata/R2.fq');
  });

  it('takes a list that is pasted as JSON', () => {
    const { onCommit, text } = control('input_fastq', 'reads', '');
    fireEvent.change(text, { target: { value: '["a.fq", "b.fq"]' } });
    fireEvent.blur(text);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(['a.fq', 'b.fq']);
  });

  it('keeps its list in the bulk edit', () => {
    const reads = fieldOf(step('n', 'input_fastq', { reads: ['a.fq'] }), 'reads', catalogue);
    expect(typedValue(reads, 'b.fq')).toEqual({ value: ['b.fq'] });
    expect(typedValue(reads, '"b.fq"\nc.fq')).toEqual({ value: ['b.fq', 'c.fq'] });
    expect(typedValue(reads, '')).toEqual({ value: undefined });
    const reference = fieldOf(step('n', 'input_fasta'), 'reference', catalogue);
    expect(typedValue(reference, '"C:\\genome.fa"')).toEqual({ value: 'C:\\genome.fa' });
  });

  it('makes the node a line taller for each', () => {
    const height = (reads: unknown) => estimateNodeHeight(step('n', 'input_fastq', { reads }), catalogue.input_fastq, []);
    expect(height(['a', 'b', 'c']) - height(['a'])).toBe(2 * NODE_TEXT_LINE_H);
    expect(height('')).toBe(height(['a']));
  });
});

describe('Issues', () => {
  const messages = (nodes: WorkflowNode[], edges: WorkflowEdge[] = []) => (
    checkGraph(wf(nodes, edges), catalogue).map(({ kind, input, message }) => [kind, input, message.key]));

  it.each(EACH.filter(([, key]) => key !== 'vcf_index'))('asks %s for a value of %s, not for a link', (type, key) => {
    expect(messages([step('n', type, defaultsFor(catalogue[type]))])).toEqual([['value', key, 'issues.set']]);
    expect(messages([step('n', type, { [key]: 'data/x' })])).toEqual([]);
    expect(messages([step('f', 'input_file', { file: 'x' }), step('n', type, { [key]: '' })], [link('f', 'file', 'n', key)])).toEqual([]);
  });

  it('counts an empty list as no file', () => {
    expect(messages([step('n', 'input_fastq', { reads: [] })])).toHaveLength(1);
    expect(messages([step('n', 'input_fastq', { reads: [' '] })])).toHaveLength(1);
    expect(messages([step('n', 'input_fastq', { reads: ['a.fq'] })])).toHaveLength(0);
  });

  it('words what the engine finds in the same way, also inside a subgraph', () => {
    getDefaultStore().set(issueSourcesAtom, sources => ({ ...sources, objectInfo: catalogue }));
    const inner = step('ref', 'input_fasta');
    const workflow = wf([step('n', 'input_fasta'), step('sub', 'subgraph', { workflow: { nodes: [inner], edges: [] } })]);
    const code = 'missing_required_input' as const;
    const missing = (id: string) => `Node '${id}' (input_fasta) missing required input 'reference'`;
    const found = publishEngineErrors(workflow, { node_errors: {
      n: [{ code, message: missing('n'), input: 'reference' }],
      sub: [{ code, message: `Subgraph 'sub': ${missing('ref')}` }],
    } });
    expect(found.map(({ kind, id, message }) => [kind, id, message.key])).toEqual([
      ['value', 'value:n:reference', 'issues.set'], ['value', 'value:sub/ref:reference', 'issues.set'],
    ]);
  });
});

describe('what Run on Cloud sends', () => {
  it.each(EACH)('finds the file of %s in %s', (type, key) => {
    const several = type === 'input_fastq';
    const kind = type === 'input_directory' ? 'directory' : 'file';
    const named = several ? ['data/R1.fq', 'uploads/team/1__R2.fq'] : ['data/mine'];
    const workflow = wf([step('n', type, { ...defaultsFor(catalogue[type]), [key]: several ? named : named[0] })]);
    // A key of the team's storage needs no upload from the desktop; the hosted editor names it to the worker.
    expect(collectLocalInputArtifacts(workflow, {}, catalogue).map(file => [file.path, file.kind])).toEqual([[named[0], kind]]);
    expect(collectLocalInputArtifacts(workflow, {}, catalogue, { includeCloudUploads: true }).map(file => file.path)).toEqual(named);
  });
});

describe('the Files panel', () => {
  it('lets a folder be dragged, as a folder and not as a file', async () => {
    render(<WorkspacePanel onClose={() => {}} />);
    const row = (await screen.findByText('pod5')).closest<HTMLElement>('[draggable]')!;
    expect(row).toHaveAttribute('draggable', 'true');
    const carried = new Map<string, string>();
    fireEvent.dragStart(row, { dataTransfer: { setData: (type: string, value: string) => carried.set(type, value) } });
    await waitFor(() => expect(carried.get(WORKSPACE_FOLDER_DRAG)).toBe('pod5'));
    expect(carried.has(WORKSPACE_FILE_DRAG)).toBe(false);
  });
});

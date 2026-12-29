// An own file in a step that was told to take what it holds for a web address,
// as the input steps of older templates were, or for an NCBI accession: the
// edit that puts the file in also lets the step tell by itself what it holds,
// as one undo step. The canvas and the Inspector stand on a real tab with its
// real undo history, and the steps are those of the catalogue.
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useRef, useState } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { useCanvasEditing } from '../app/useCanvasEditing';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { WORKSPACE_FILE_DRAG } from '../components/canvas/FileParamControl';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import BatchSampleSheetModal, { type SampleSheetRun } from '../components/modals/BatchSampleSheetModal';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import InspectorPanel from '../features/inspector/InspectorPanel';
import { inspectorTabAtom } from '../features/inspector/inspectorState';
import { ModalHost } from '../features/modals/ModalHost';
import { closeModal, openModal } from '../features/modals/modalRegistry';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { nodeCatalogAtom, openWorkflowAtom } from '../state/openTab';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';
import { withParams } from '../utils/ownFile';
import { measureCanvasInTests } from './helpers/canvasHarness';
import { installTestCommands, type TestCommands } from './helpers/commands';
// Loaded here, where no case waits a limited time for it.
import '../components/canvas/WorkspaceFilePicker';

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: vi.fn(async (path: string) => {
    if (!path.startsWith('/workspace/files')) throw new Error('offline');
    return { path: '.', entries: [{ name: 'own.fastq', path: 'own.fastq', type: 'file' }, { name: 'genome', path: 'genome', type: 'directory' }] };
  }),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const catalogue = normalizeObjectInfo(rawMetadata);
const ADDRESS = 'https://example.org/data/reads.fastq.gz';
const OTHER = 'ftp://example.org/data/other.fastq.gz';

const step = (type: string, params: Record<string, unknown>, id = 'in'): WorkflowNode => ({ id, type, position: [0, 0], params });
const workflowOf = (nodes: WorkflowNode[]): Workflow => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', nodes, edges: [], outputs: {} });

type Editor = ReturnType<typeof useWorkflow> & { history: ReturnType<typeof useCanvasEditing>['history']; canvas: WorkflowCanvasRef | null };
const api: { current: Editor | null } = { current: null };

function EditorWithInspector() {
  const editor = useWorkflow();
  const [owner] = useState(() => ({}));
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const { canvasProps, history } = useCanvasEditing({
    owner, workflow: editor.activeWorkflow, objectInfo: catalogue, canvasRef,
    edit: partial => editor.editWorkflow(editor.activeIndex, partial),
  });
  api.current = { ...editor, history, get canvas() { return canvasRef.current; } };
  return (
    <>
      <WorkflowCanvas ref={canvasRef} {...canvasProps} />
      <InspectorPanel host={{ objectInfo: catalogue, focusNode: vi.fn() }} onClose={vi.fn()} />
    </>
  );
}

const store = getDefaultStore();
let commands: TestCommands;

beforeAll(() => { Element.prototype.scrollIntoView ??= () => undefined; });
beforeEach(async () => {
  localStorage.clear();
  await setLanguage('en');
  store.set(resetSubgraphNavAtom);
  store.set(inspectorTabAtom, 'parameters');
  commands = installTestCommands({ get canvas() { return api.current?.canvas ?? null; } } as Parameters<typeof installTestCommands>[0]);
});
afterEach(() => {
  act(() => closeModal('bulkParams'));
  cleanup();
  commands.dispose();
  store.set(openWorkflowAtom, null);
  store.set(nodeCatalogAtom, {});
});

async function open(node: WorkflowNode) {
  render(<EditorWithInspector />);
  act(() => api.current!.addWorkflow(workflowOf([node])));
  await waitFor(() => expect(document.querySelector('.react-flow__node[data-id="in"]')).not.toBeNull());
  act(() => requestNodeSelection(['in']));
  await screen.findByRole('tab', { name: 'Parameters' });
}
const params = () => api.current!.activeWorkflow.nodes[0].params;
const row = (key: string, where: 'node' | 'inspector') => document.querySelector<HTMLElement>(
  where === 'node' ? `.bio-node[data-node-id="in"] [data-widget="${key}"]` : `[data-param="${key}"]`)!;
const textOf = (key: string, where: 'node' | 'inspector') => row(key, where).querySelector<HTMLInputElement | HTMLTextAreaElement>('input, textarea')!;
function type(key: string, text: string, where: 'node' | 'inspector' = 'node') {
  const field = textOf(key, where);
  fireEvent.focus(field);
  fireEvent.change(field, { target: { value: text } });
  fireEvent.blur(field);
}
function drop(key: string, path: string) {
  const dataTransfer = { types: [WORKSPACE_FILE_DRAG, 'text/plain'], getData: (kind: string) => (kind === WORKSPACE_FILE_DRAG ? path : ''), dropEffect: 'none' };
  fireEvent.drop(row(key, 'node').querySelector('.bio-file-field')!, { dataTransfer });
}
/** The edit was one step: one Undo brings the file field and the source back as they were. */
function undone(before: Record<string, unknown>) {
  act(() => { api.current!.history.undo(); });
  expect(params()).toEqual(before);
}

describe('an own file in a step that reads web addresses only', () => {
  // Input FASTQ declares no Source, so a person could neither see nor change it.
  const hidden = { reads: [ADDRESS], source: 'url' };
  const shown = { file: ADDRESS, source: 'url' };

  it('is read as a file when it was chosen with Browse, and one Undo takes both back', async () => {
    await open(step('input_fastq', hidden));
    fireEvent.click(row('reads', 'node').querySelector('.bio-file-browse')!);
    fireEvent.click(await screen.findByText('own.fastq'));
    expect(params()).toEqual({ reads: ['own.fastq'], source: 'auto' });
    undone(hidden);
  });

  it('is read as a file when it was dropped', async () => {
    await open(step('input_file', shown));
    drop('file', 'data/own.tsv');
    expect(params()).toEqual({ file: 'data/own.tsv', source: 'auto' });
    undone(shown);
  });

  it.each(['node', 'inspector'] as const)('is read as a file when its path was typed or pasted: %s', async where => {
    await open(step('input_fastq', hidden));
    type('reads', '"C:\\data\\own_R1.fastq"\n/data/own_R2.fastq', where);
    expect(params()).toEqual({ reads: ['C:\\data\\own_R1.fastq', '/data/own_R2.fastq'], source: 'auto' });
    undone(hidden);
  });

  it('is read as a file beside an address', async () => {
    await open(step('input_fastq', hidden));
    type('reads', `${ADDRESS}\nown_R2.fastq`);
    expect(params()).toEqual({ reads: [ADDRESS, 'own_R2.fastq'], source: 'auto' });
  });

  it('changes nothing else: another address and an emptied field leave the source as it is', async () => {
    await open(step('input_file', shown));
    type('file', OTHER);
    expect(params()).toEqual({ file: OTHER, source: 'url' });
    type('file', '');
    expect(params().source).toBe('url');
    type('file', 'own.tsv');
    expect(params()).toEqual({ file: 'own.tsv', source: 'auto' });
  });
});

describe('what a step is told after an edit', () => {
  const after = (type: string, before: Record<string, unknown>, given: Record<string, unknown>, info: ObjectInfo = catalogue) => (
    withParams(info[type], before, given).source);

  it.each([
    ['NC_045512.2', 'ncbi'],
    ['U00096, NZ_CP012345.1', 'ncbi'],
    ['data/genome.fa', 'auto'],
    ['C:\\data\\genome', 'auto'],
    ['genome.2bit', 'auto'],
    [ADDRESS, 'auto'],
  ])('that reads NCBI accessions: %s', (value, source) => {
    expect(after('input_fasta', { reference: 'NC_000913.3', source: 'ncbi' }, { reference: value })).toBe(source);
  });

  it('keeps a source that is set in the same edit, one that reads the file, and none', () => {
    expect(after('input_file', { source: 'auto' }, { file: 'own.tsv', source: 'url' })).toBe('url');
    expect(after('input_file', { source: 'local' }, { file: 'own.tsv' })).toBe('local');
    expect(withParams(catalogue.input_file, {}, { file: 'own.tsv' })).toEqual({ file: 'own.tsv' });
  });

  it('goes by the file field alone, and by what the step calls its sources', () => {
    expect(after('input_file', { file: ADDRESS, source: ' URL ' }, { email: 'a/b' })).toBe(' URL ');
    expect(after('input_file', { file: ADDRESS, source: ' URL ' }, { file: 'own.tsv' })).toBe('auto');
    const own = structuredClone(catalogue.input_file);
    own.input_types!.optional!.source.options = ['disk', 'url'];
    expect(after('mine', { source: 'url' }, { file: 'own.tsv' }, { mine: own })).toBe('url');
    expect(withParams(null, { source: 'url' }, { file: 'own.tsv' }).source).toBe('url');
  });
});

describe('an own file given to several steps at once', () => {
  const nodes = [
    step('input_file', { file: ADDRESS, source: 'url' }, 'a'),
    step('input_file', { file: ADDRESS }, 'b'),
  ];

  it('is read as a file by each of them after a bulk edit', async () => {
    store.set(nodeCatalogAtom, catalogue);
    store.set(openWorkflowAtom, workflowOf(nodes));
    render(<ModalHost />);
    act(() => openModal('bulkParams', { nodeIds: ['a', 'b'] }));
    await screen.findByRole('dialog', { name: 'Bulk parameter edit' });
    fireEvent.change(screen.getByRole('textbox', { name: 'file' }), { target: { value: 'data/own.tsv' } });
    fireEvent.click(screen.getByRole('button', { name: /^Apply to/ }));
    const saved = commands.services.editNodes.mock.calls[0][0] as WorkflowNode[];
    expect(saved.map(node => node.params)).toEqual([{ file: 'data/own.tsv', source: 'auto' }, { file: 'data/own.tsv' }]);
  });

  it('is read as a file in the runs of a sample sheet, and an address there as an address', async () => {
    const onSubmit = vi.fn<(runs: SampleSheetRun[]) => Promise<readonly string[]>>().mockResolvedValue(['r']);
    render(<BatchSampleSheetModal workflow={workflowOf([nodes[0]])} objectInfo={catalogue} onClose={vi.fn()} onSubmit={onSubmit} />);
    fireEvent.change(document.querySelector('textarea')!, { target: { value: `sample,file\ns1,data/own.tsv\ns2,${OTHER}` } });
    fireEvent.click(screen.getByRole('button', { name: /^Queue/ }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params)).toEqual([
      { file: 'data/own.tsv', source: 'auto' }, { file: OTHER, source: 'url' },
    ]);
  });
});

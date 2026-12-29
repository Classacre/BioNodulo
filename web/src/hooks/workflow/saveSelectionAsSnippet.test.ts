import type { TFunction } from 'i18next';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { serializeSelection } from '../../components/canvas/clipboard';
import { toast } from '../../state/notifications';
import { listWorkflowSnippets } from '../../state/workflowSnippets';
import type { Workflow, WorkflowNode } from '../../types';
import { LOCAL_BROWSER_STORAGE_SCOPE, resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import { deriveView } from '../../utils/subgraphView';
import { saveSelectionAsSnippet, type SnippetSave } from './saveSelectionAsSnippet';

const asked = vi.hoisted(() => ({ answer: vi.fn(async (): Promise<string | null> => 'My snippet') }));
vi.mock('../../state/dialogs', () => ({ promptDialog: asked.answer }));

const t = ((key: string) => key) as unknown as TFunction;
const workflow: Workflow = {
  id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '',
  nodes: ['a', 'b', 'c'].map(id => ({ id, type: 'fastqc', position: [0, 0] as [number, number], params: {} })),
  edges: [
    { id: 'ab', from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } },
    { id: 'bc', from: { node: 'b', output: 'out' }, to: { node: 'c', input: 'in' } },
  ],
};
/** The canvas on the level at `path`, with these nodes selected. */
const canvas = (ids: string[], { nodes, edges } = workflow, path: string[] = []) => {
  const shown = deriveView(nodes, edges, path)!;
  return {
    getSelectedNodeIds: () => ids,
    actions: { copy: (picked: string[]) => serializeSelection(shown.nodes, shown.edges, picked, { prefix: path.map(id => `${id}.`).join('') }) },
  } as unknown as WorkflowCanvasRef;
};

function save(patch: Partial<SnippetSave> = {}): SnippetSave {
  const owner = {};
  return { storageScope: LOCAL_BROWSER_STORAGE_SCOPE, owner, ownerRef: { current: owner }, canvas: canvas(['a', 'b']), t, ...patch };
}

afterEach(() => {
  localStorage.clear();
  asked.answer.mockClear();
  vi.restoreAllMocks();
});

describe('saving the selection as a snippet', () => {
  it('keeps the selected nodes and the links between them under the name given', async () => {
    await saveSelectionAsSnippet(save());
    const [snippet] = listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE);
    expect(snippet.name).toBe('My snippet');
    expect(snippet.nodes.map(node => node.id)).toEqual(['a', 'b']);
    expect(snippet.edges.map(edge => edge.id)).toEqual(['ab']);
  });

  it('keeps the steps selected inside a subgraph, under their own ids, with the nodes of a selected frame', async () => {
    const frame: WorkflowNode = { id: 'g', type: 'group', position: [0, 0], params: {} };
    const inner = { nodes: [frame, ...workflow.nodes.map((node, index) => (index < 2 ? { ...node, parentId: 'g' } : node))], edges: workflow.edges };
    const nested: Workflow = { ...workflow, nodes: [{ id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: inner } }], edges: [] };
    const success = vi.spyOn(toast, 'success');
    await saveSelectionAsSnippet(save({ canvas: canvas(['sub.g'], nested, ['sub']) }));
    const [snippet] = listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE);
    expect(snippet.nodes.map(node => [node.id, node.parentId])).toEqual([['g', undefined], ['a', 'g'], ['b', 'g']]);
    expect(snippet.edges.map(edge => [edge.from.node, edge.to.node])).toEqual([['a', 'b']]);
    expect(success).toHaveBeenCalledOnce();
  });

  it('keeps nothing and says so when the selection holds no node of the workflow', async () => {
    const nested: Workflow = {
      ...workflow, nodes: [{ id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: { nodes: workflow.nodes, edges: [] } } }], edges: [],
    };
    const info = vi.spyOn(toast, 'info');
    await saveSelectionAsSnippet(save({ canvas: canvas(['sub.__subgraph_io_inputs__'], nested, ['sub']) }));
    expect(info).toHaveBeenCalledExactlyOnceWith('snippets.selectAtLeastOne');
    expect(asked.answer).not.toHaveBeenCalled();
    expect(listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE)).toEqual([]);
  });

  it('asks nothing without a selection or where nothing may be kept', async () => {
    await saveSelectionAsSnippet(save({ canvas: canvas([]) }));
    await saveSelectionAsSnippet(save({ storageScope: resolveBrowserStorageScope(null) }));
    expect(asked.answer).not.toHaveBeenCalled();
    expect(listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE)).toEqual([]);
  });

  it('keeps nothing when the storage owner changed while the name was asked for', async () => {
    const owner = {};
    const ownerRef = { current: owner };
    asked.answer.mockImplementationOnce(async () => {
      ownerRef.current = {};
      return 'Too late';
    });
    await saveSelectionAsSnippet(save({ owner, ownerRef }));
    expect(listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE)).toEqual([]);
  });
});

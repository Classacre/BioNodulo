import type { TFunction } from 'i18next';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { listWorkflowSnippets } from '../../state/workflowSnippets';
import type { Workflow } from '../../types';
import { LOCAL_BROWSER_STORAGE_SCOPE, resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import { saveSelectionAsSnippet, type SnippetSave } from './saveSelectionAsSnippet';

const asked = vi.hoisted(() => ({ answer: vi.fn(async (): Promise<string | null> => 'My snippet') }));
vi.mock('../../state/dialogs', () => ({ promptDialog: asked.answer }));

const t = ((key: string) => key) as unknown as TFunction;
const workflow: Workflow = {
  id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', groups: [],
  nodes: ['a', 'b', 'c'].map(id => ({ id, type: 'fastqc', position: [0, 0] as [number, number], params: {} })),
  edges: [
    { id: 'ab', from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } },
    { id: 'bc', from: { node: 'b', output: 'out' }, to: { node: 'c', input: 'in' } },
  ],
};
const canvas = (ids: string[]) => ({ getSelectedNodeIds: () => ids }) as unknown as WorkflowCanvasRef;

function save(patch: Partial<SnippetSave> = {}): SnippetSave {
  const owner = {};
  return { workflow, storageScope: LOCAL_BROWSER_STORAGE_SCOPE, owner, ownerRef: { current: owner }, canvas: canvas(['a', 'b']), t, ...patch };
}

afterEach(() => {
  localStorage.clear();
  asked.answer.mockClear();
});

describe('saving the selection as a snippet', () => {
  it('keeps the selected nodes and the links between them under the name given', async () => {
    await saveSelectionAsSnippet(save());
    const [snippet] = listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE);
    expect(snippet.name).toBe('My snippet');
    expect(snippet.nodes.map(node => node.id)).toEqual(['a', 'b']);
    expect(snippet.edges.map(edge => edge.id)).toEqual(['ab']);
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

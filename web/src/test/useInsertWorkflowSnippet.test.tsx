import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import { SNIPPET_PROVIDER } from '../commands/snippetPaletteProvider';
import type { CanvasActions, WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { CommandPaletteHost } from '../components/ui/CommandPalette';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { useInsertWorkflowSnippet } from '../hooks/workflow/useInsertWorkflowSnippet';
import { setLanguage } from '../i18n';
import { closeCommandPalette, isCommandPaletteOpen } from '../state/commandPalette';
import { toast } from '../state/notifications';
import { listWorkflowSnippets, saveWorkflowSnippet, type WorkflowSnippet } from '../state/workflowSnippets';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { LOCAL_BROWSER_STORAGE_SCOPE, resolveBrowserStorageScope } from '../utils/browserStorageScope';
import { installTestCommands, type TestCommands } from './helpers/commands';

const nodes: WorkflowNode[] = [
  { id: 'source', type: 'string_format', position: [100, 40], params: { template: 'A', variables_json: '{}' } },
  { id: 'target', type: 'string_format', position: [540, 40], params: { template: 'Unused', variables_json: '{}' } },
];
const edges: WorkflowEdge[] = [{ id: 'edge', from: { node: 'source', output: 'text' }, to: { node: 'target', input: 'template' } }];

function save(name = 'QC pair', scope = LOCAL_BROWSER_STORAGE_SCOPE): WorkflowSnippet {
  return saveWorkflowSnippet({ name, nodes, edges }, scope);
}

function canvasWith(paste: CanvasActions['paste']): WorkflowCanvasRef {
  return { actions: { paste } } as unknown as WorkflowCanvasRef;
}

// The palette's body loads on first use.
beforeAll(() => loadNodeSearches());

describe('inserting a saved snippet', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  function setup(options: { scope?: typeof LOCAL_BROWSER_STORAGE_SCOPE; current?: boolean; canvas?: WorkflowCanvasRef | null } = {}) {
    const isCurrent = vi.fn(() => options.current ?? true);
    const getCanvas = vi.fn(() => (options.canvas === undefined ? null : options.canvas));
    return renderHook(() => useInsertWorkflowSnippet({
      storageScope: options.scope ?? LOCAL_BROWSER_STORAGE_SCOPE, isCurrent, getCanvas,
    }));
  }

  it('pastes the snippet like a copy, with its nodes and the links between them, and says so', () => {
    const success = vi.spyOn(toast, 'success');
    const snippet = save();
    const paste = vi.fn<CanvasActions['paste']>(() => nodes);
    const { result } = setup({ canvas: canvasWith(paste) });

    act(() => result.current.insert(snippet.id));

    expect(paste).toHaveBeenCalledTimes(1);
    const [payload, options] = paste.mock.calls[0];
    // No place is given: the canvas puts it at the pointer, clear of other nodes.
    expect(options).toBeUndefined();
    expect(payload.nodes.map(node => [node.id, node.params])).toEqual(nodes.map(node => [node.id, node.params]));
    expect(payload.edges).toEqual(edges);
    expect(payload.bbox).toMatchObject({ x: 100, y: 40 });
    expect(success).toHaveBeenCalledWith('Snippet inserted', { message: 'QC pair' });
  });

  it('inserts nothing for a snippet that is gone, without a canvas, or once the document has changed', () => {
    const snippet = save();
    const paste = vi.fn<CanvasActions['paste']>(() => nodes);

    setup({ canvas: canvasWith(paste) }).result.current.insert('snippet_missing');
    setup({ canvas: null }).result.current.insert(snippet.id);
    setup({ canvas: canvasWith(paste), current: false }).result.current.insert(snippet.id);

    expect(paste).not.toHaveBeenCalled();
  });

  it('lists the snippets of its own storage scope only, and none for a guest', () => {
    save('Desktop graph');
    const cloud = resolveBrowserStorageScope({ editorMode: true, user: { id: 'user' }, team: { id: 'team' } });
    save('Team graph', cloud);
    const paste = vi.fn<CanvasActions['paste']>(() => nodes);

    expect(setup().result.current.list().map(entry => entry.name)).toEqual(['Desktop graph']);
    expect(setup({ scope: cloud }).result.current.list().map(entry => entry.name)).toEqual(['Team graph']);
    const guest = setup({ scope: resolveBrowserStorageScope(null), canvas: canvasWith(paste) }).result.current;
    expect(guest.list()).toEqual([]);
    guest.insert(listWorkflowSnippets(LOCAL_BROWSER_STORAGE_SCOPE)[0].id);
    expect(paste).not.toHaveBeenCalled();
  });
});

describe('the snippets in the palette', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    Element.prototype.scrollIntoView = vi.fn();
    localStorage.clear();
  });

  afterEach(() => {
    closeCommandPalette();
    commands?.dispose();
    vi.restoreAllMocks();
  });

  function install(snippets: WorkflowSnippet[]) {
    commands = installTestCommands({ services: { listSnippets: vi.fn(() => snippets) } });
    return commands;
  }

  it('are rows that name the snippet and its size, found by name, and insert it when chosen', () => {
    const qc = save('QC pair');
    const trim = save('Trim and align');
    const { services } = install([trim, qc]);
    const ctx = { services } as unknown as Parameters<typeof SNIPPET_PROVIDER.search>[1];
    const t = ((key: string, values?: { count?: number }) => (key === 'snippets.nodeCount' ? `${values?.count} nodes` : key === 'snippets.group' ? 'Snippets' : key)) as unknown as Parameters<typeof SNIPPET_PROVIDER.search>[2];

    expect(SNIPPET_PROVIDER.search('', ctx, t).map(row => [row.label, row.description])).toEqual([
      ['Trim and align', '2 nodes'], ['QC pair', '2 nodes'],
    ]);
    expect(SNIPPET_PROVIDER.search('qc', ctx, t).map(row => row.label)).toEqual(['QC pair']);
    expect(SNIPPET_PROVIDER.search('snippets', ctx, t)).toHaveLength(2);

    void SNIPPET_PROVIDER.search('qc', ctx, t)[0].run();
    expect(services.insertSnippet).toHaveBeenCalledWith(qc.id);
  });

  it('Insert snippet opens the palette with the snippets alone, searchable, and no number to type', async () => {
    const qc = save('QC pair');
    const { services } = install([qc]);
    render(<CommandPaletteHost />);

    await act(async () => { await executeCommand('workflow.insertSnippet'); });

    expect(isCommandPaletteOpen()).toBe(true);
    const field = screen.getByRole('textbox', { name: 'Search commands' });
    expect(field).toHaveAttribute('placeholder', 'Search snippets...');
    expect(screen.getAllByRole('option').map(row => row.querySelector('.bn-ui-command-label')?.textContent)).toEqual(['QC pair']);
    fireEvent.change(field, { target: { value: 'nothing like it' } });
    expect(await screen.findByText('No snippets match')).toBeInTheDocument();
    fireEvent.change(field, { target: { value: 'qc' } });
    fireEvent.keyDown(await screen.findByRole('option'), { key: 'Enter' });

    expect(services.insertSnippet).toHaveBeenCalledWith(qc.id);
    expect(isCommandPaletteOpen()).toBe(false);
  });

  it('Insert snippet says there are none instead of opening an empty list', async () => {
    const info = vi.spyOn(toast, 'info');
    install([]);

    await act(async () => { await executeCommand('workflow.insertSnippet'); });

    expect(isCommandPaletteOpen()).toBe(false);
    expect(info).toHaveBeenCalledWith('No snippets yet - select nodes and run "Save selection as snippet"');
  });
});

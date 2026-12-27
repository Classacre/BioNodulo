// Two things people typed into the palette and did not find: putting steps
// into a subgraph, and opening a workflow file.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { APP_MENU, appMenuCommandIds } from '../commands/appMenu';
import { executeCommand } from '../commands/registry';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { CommandPaletteHost } from '../components/ui/CommandPalette';
import { loadFuzzyMatcher } from '../features/nodeSearch/fuzzyMatcher';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import { closeCommandPalette, openCommandPalette } from '../state/commandPalette';
import type { Workflow } from '../types';
import { installTestCommands, type TestCommands, type TestContext } from './helpers/commands';

const catalogue = normalizeObjectInfo(rawMetadata);
const actions = { convertSelectionToSubgraph: vi.fn(), unpackSubgraph: vi.fn() };
const workflow = {
  id: 'wf', version: '1', app: 'bionodulo', name: 'W', description: '', edges: [], outputs: {},
  nodes: [
    { id: 'a', type: 'fastqc', position: [0, 0], params: {} }, { id: 'b', type: 'multiqc', position: [0, 0], params: {} },
    { id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: { nodes: [], edges: [] } } },
  ],
} as unknown as Workflow;

beforeAll(async () => { await Promise.all([loadNodeSearches(), loadFuzzyMatcher()]); });

let commands: TestCommands;
function open(selected: string[], context: TestContext = {}) {
  const canvas = { getSelectedNodeIds: () => selected, getSelectedLinkIds: () => [], getSelectedFrameIds: () => [], actions } as unknown as WorkflowCanvasRef;
  commands = installTestCommands({
    canvas, hasSelection: selected.length > 0, ...context,
    services: { getActiveWorkflow: () => workflow, nodeCatalog: () => catalogue, ...context.services },
  });
  render(<CommandPaletteHost />);
  act(() => openCommandPalette());
}
const type = (query: string) => fireEvent.change(screen.getByRole('textbox'), { target: { value: query } });
const rows = () => screen.getAllByRole('option').map(option => option.querySelector('.bn-ui-command-label')?.textContent);
const chosen = () => screen.getByRole('option', { selected: true }).querySelector('.bn-ui-command-label')?.textContent;

beforeEach(async () => {
  await setLanguage('en');
  Element.prototype.scrollIntoView = vi.fn();
  vi.clearAllMocks();
});
afterEach(() => {
  closeCommandPalette();
  commands.dispose();
});

describe('subgraphs', () => {
  it('are made and unpacked from the palette', () => {
    open(['a', 'b']);
    type('convert to subgraph');
    expect(chosen()).toBe('Convert to subgraph');
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(actions.convertSelectionToSubgraph).toHaveBeenCalledOnce();
  });

  it('need two steps to be made and one to be unpacked', async () => {
    open(['a']);
    await expect(executeCommand('canvas.convertToSubgraph')).resolves.toBe(false);
    await expect(executeCommand('canvas.unpackSubgraph')).resolves.toBe(false);
    commands.dispose();
    open(['sub']);
    await expect(executeCommand('canvas.unpackSubgraph')).resolves.toBe(true);
    expect(actions.unpackSubgraph).toHaveBeenCalledExactlyOnceWith('sub');
  });

  it('stand in the Edit menu beside the groups', () => {
    open([]);
    const ids = appMenuCommandIds(APP_MENU.find(section => section.id === 'edit')!.items);
    expect(ids.slice(ids.indexOf('canvas.group'), ids.indexOf('canvas.group') + 4))
      .toEqual(['canvas.group', 'canvas.ungroup', 'canvas.convertToSubgraph', 'canvas.unpackSubgraph']);
  });
});

describe('opening a workflow file', () => {
  it.each(['open workflow', 'open file', 'open a workflow file', 'load workflow', 'import'])('is what "%s" and Enter do, with every step of the library beside it', query => {
    open([]);
    type(query);
    expect(chosen()).toBe('Import workflow');
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('import');
    expect(commands.services.addNode).not.toHaveBeenCalled();
  });

  it('is among the first rows for "open"', () => {
    open([]);
    type('open');
    expect(rows().slice(0, 8)).toContain('Import workflow');
  });

  it('comes after the workflows of the account in the hosted editor', () => {
    open([], { editorMode: true });
    type('open workflow');
    expect(chosen()).toBe('Open workflow...');
    expect(rows()).toContain('Import workflow');
  });
});

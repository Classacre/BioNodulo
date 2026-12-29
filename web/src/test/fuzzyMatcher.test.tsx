// The typo matcher (fuse.js) is loaded by the first node search, not with the
// editor. Every case starts with fresh modules, so the library has not been
// asked for, and holds its file back until release() lets it arrive.
import { act, cleanup, fireEvent, render, renderHook, screen, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NodeMetadata, ObjectInfo } from '../types';

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: vi.fn(() => Promise.reject(new Error('offline'))),
}));
const notifyCodeLoadFailure = vi.hoisted(() => vi.fn(() => true));
vi.mock('../utils/codeLoadNotice', () => ({ notifyCodeLoadFailure }));

const fuse = { loads: 0, arrive: () => {}, refuse: () => {} };

function node(id: string, display_name: string, description = ''): NodeMetadata {
  return { id, display_name, category: 'read_preprocessing', description };
}
const catalogueOf = (...nodes: NodeMetadata[]): ObjectInfo => Object.fromEntries(nodes.map(meta => [meta.id, meta]));

const plain = catalogueOf(node('fastqc', 'FastQC'), node('trimmomatic', 'Trimmomatic'), node('sort_bam', 'Sort BAM'));
// Two nodes that a description lists while the matcher is on its way.
const described = catalogueOf(
  node('trimmomatic', 'Trimmomatic'),
  node('log_viewer', 'Log Viewer', 'Shows a trimomatic log'),
  node('report_viewer', 'Report Viewer', 'Shows a trimomatic report'),
);

async function settle(end: () => void) {
  const { loadFuzzyMatcher } = await import('../features/nodeSearch/fuzzyMatcher');
  await act(async () => {
    end();
    await loadFuzzyMatcher();
  });
}
const release = () => settle(fuse.arrive);

beforeEach(() => {
  vi.resetModules();
  notifyCodeLoadFailure.mockClear();
  Element.prototype.scrollIntoView = vi.fn();
  fuse.loads = 0;
  const file = new Promise<void>((resolve, reject) => {
    fuse.arrive = resolve;
    fuse.refuse = () => reject(new TypeError('Failed to fetch dynamically imported module: /assets/fuse.js'));
  });
  file.catch(() => undefined);
  vi.doMock('fuse.js', async importOriginal => {
    fuse.loads += 1;
    await file;
    return importOriginal();
  });
});
afterEach(() => {
  cleanup();
  vi.doUnmock('fuse.js');
});

interface Search {
  box: HTMLElement;
  added: ReturnType<typeof vi.fn>;
  /** The id of each node added, in order. */
  addedIds: () => string[];
  rows: () => string[];
  highlighted: () => string | null;
  close: () => void;
}

/** The palette's body and Quick Add's search load on first use too; here they are there. */
async function loadSearches() {
  await (await import('../features/nodeSearch/searchesOnFirstUse')).loadNodeSearches();
}

const titles = (selector: string) => [...document.querySelectorAll(selector)].map(row => row.textContent ?? '');

async function openPalette(catalogue: ObjectInfo): Promise<Search> {
  const { installTestCommands } = await import('./helpers/commands');
  const { CommandPaletteHost } = await import('../components/ui/CommandPalette');
  const { openCommandPalette, closeCommandPalette } = await import('../state/commandPalette');
  await loadSearches();
  const added = vi.fn();
  installTestCommands({ services: { nodeCatalog: () => catalogue, addNode: added } });
  render(<CommandPaletteHost />);
  act(() => openCommandPalette());
  return {
    box: screen.getByRole('textbox'),
    added,
    addedIds: () => added.mock.calls.map(call => call[0].id),
    rows: () => titles('.bn-ui-command-label').map(title => title.replace(/^Add /, '')),
    highlighted: () => titles('[data-active="true"] .bn-ui-command-label')[0]?.replace(/^Add /, '') ?? null,
    close: () => act(() => closeCommandPalette()),
  };
}

async function openQuickAddSearch(catalogue: ObjectInfo): Promise<Search> {
  await import('../i18n');
  const { default: QuickAdd } = await import('../components/canvas/QuickAdd');
  const { openQuickAdd, closeQuickAdd } = await import('../features/canvasInput/quickAdd');
  await loadSearches();
  const added = vi.fn();
  render(<ReactFlowProvider><QuickAdd objectInfo={catalogue} hostRef={{ current: null }} onAdd={added} /></ReactFlowProvider>);
  act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 } }));
  return {
    box: screen.getByRole('combobox'),
    added,
    addedIds: () => added.mock.calls.map(call => call[0].id),
    rows: () => titles('.quick-add-option-title'),
    highlighted: () => titles('[aria-selected="true"] .quick-add-option-title')[0] ?? null,
    close: () => act(() => closeQuickAdd()),
  };
}

async function openNodesPanel(catalogue: ObjectInfo): Promise<Search> {
  await import('../i18n');
  const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
  const added = vi.fn();
  const view = render(
    <NodeLibraryPanel objectInfo={catalogue} onAddNode={added} onAddGeneratedNode={vi.fn()} onClose={() => view.unmount()} />,
  );
  return {
    box: screen.getByRole('combobox'),
    added,
    addedIds: () => added.mock.calls.map(call => call[0].id),
    rows: () => titles('.node-search-result-title'),
    highlighted: () => titles('[aria-selected="true"] .node-search-result-title')[0] ?? null,
    close: () => view.unmount(),
  };
}

const SEARCHES = [
  ['the command palette', openPalette, 'No commands or nodes match'],
  ['Quick Add', openQuickAddSearch, 'No nodes match "trimomatic"'],
  ['the Nodes panel', openNodesPanel, 'No nodes match "trimomatic"'],
] as const;

const type = (search: Search, value: string) => fireEvent.change(search.box, { target: { value } });
const press = (search: Search, key: string) => fireEvent.keyDown(search.box, { key });

describe('node search without the typo matcher', () => {
  it('is not loaded by the index or the ranking, which find a name, its start and two swapped letters', async () => {
    const { getNodeIndex } = await import('../features/nodeSearch/nodeIndex');
    const { searchNodes } = await import('../features/nodeSearch/searchNodes');
    const find = (query: string) => searchNodes(getNodeIndex(plain), query).map(match => match.meta.id);
    expect(find('fastqc')).toEqual(['fastqc']);
    expect(find('fast')).toEqual(['fastqc']);
    expect(find('fatsqc')).toEqual(['fastqc']);
    expect(find('trimomatic')).toEqual([]);
    expect(fuse.loads).toBe(0);

    await release();
    expect(find('trimomatic')).toEqual(['trimmomatic']);
    expect(fuse.loads).toBe(1);
  });

  it('is asked for by useNodeSearch once there is a query, and answers "loading" from the first render on', async () => {
    const { useNodeSearch } = await import('../utils/nodeSearch');
    const { useFuzzyMatcher } = await import('../features/nodeSearch/fuzzyMatcher');
    const states: string[] = [];
    const view = renderHook(({ query }) => {
      states.push(useFuzzyMatcher(query !== ''));
      return useNodeSearch(plain, query);
    }, { initialProps: { query: '' } });
    expect(fuse.loads).toBe(0);
    expect(states).toEqual(['idle']);

    view.rerender({ query: 'trimomatic' });
    await vi.waitFor(() => expect(fuse.loads).toBe(1));
    expect(new Set(states.slice(1))).toEqual(new Set(['loading']));
    expect(view.result.current).toEqual([]);

    await release();
    expect(view.result.current.map(match => match.meta.id)).toEqual(['trimmomatic']);
    expect(fuse.loads).toBe(1);
  });
});

describe.each(SEARCHES)('%s while the typo matcher loads', (_name, open, nothing) => {
  it('loads it on opening and lists a typo match when it arrives, without another key', async () => {
    const search = await open(plain);
    await vi.waitFor(() => expect(fuse.loads).toBe(1));
    type(search, 'fastqc');
    expect(search.rows()).toEqual(['FastQC']);
    type(search, 'trimomatic');
    expect(search.rows()).toEqual([]);

    await release();
    expect(search.rows()).toEqual(['Trimmomatic']);
    expect(search.addedIds()).toEqual([]);
  });

  it('says that nothing matches only once it is there', async () => {
    const search = await open(catalogueOf(node('sort_bam', 'Sort BAM')));
    type(search, 'trimomatic');
    expect(screen.queryByText(nothing)).toBeNull();
    expect(document.body).not.toHaveTextContent(/\b0 match/);

    await release();
    expect(screen.getByText(nothing)).toBeInTheDocument();
  });

  it('adds the node once for a typo and Enter pressed before it is there', async () => {
    const search = await open(plain);
    type(search, 'trimomatic');
    press(search, 'Enter');
    press(search, 'Enter');
    expect(search.added).not.toHaveBeenCalled();

    await release();
    expect(search.addedIds()).toEqual(['trimmomatic']);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
    expect(search.added).toHaveBeenCalledTimes(1);
  });

  it.each<[string, (search: Search) => void]>([
    ['the query was changed', search => type(search, 'trimomati')],
    ['an arrow key was pressed', search => press(search, 'ArrowDown')],
    ['the search was closed', search => search.close()],
    ['Escape was pressed', search => press(search, 'Escape')],
  ])('forgets that Enter when %s', async (_what, change) => {
    const search = await open(plain);
    type(search, 'trimomatic');
    press(search, 'Enter');
    change(search);
    await release();
    expect(search.added).not.toHaveBeenCalled();
  });

  it('acts at once on Enter when a row is listed', async () => {
    const search = await open(described);
    type(search, 'trimomatic');
    press(search, 'Enter');
    expect(search.addedIds()).toEqual(['log_viewer']);
    await release();
    expect(search.added).toHaveBeenCalledTimes(1);
  });

  it('keeps a moved highlight on its node when typo matches are listed above it, and starts at the first row otherwise', async () => {
    const search = await open(described);
    type(search, 'trimomatic');
    expect(search.rows()).toEqual(['Log Viewer', 'Report Viewer']);
    expect(search.highlighted()).toBe('Log Viewer');
    press(search, 'ArrowDown');
    expect(search.highlighted()).toBe('Report Viewer');

    await release();
    expect(search.rows()).toEqual(['Trimmomatic', 'Log Viewer', 'Report Viewer']);
    expect(search.highlighted()).toBe('Report Viewer');
    type(search, 'trimomatic log');
    expect(search.highlighted()).toBe(search.rows()[0] ?? null);
  });

  it('keeps a highlight set with the mouse when the rows move under the resting pointer', async () => {
    const search = await open(described);
    type(search, 'trimomatic');
    const rowOf = (title: string) => screen.getAllByRole('option').find(row => row.textContent?.includes(title))!;
    fireEvent.mouseMove(rowOf('Report Viewer'));
    expect(search.highlighted()).toBe('Report Viewer');

    await release();
    // What a browser reports for the row that is now under the pointer.
    fireEvent.mouseEnter(rowOf('Log Viewer'));
    expect(search.highlighted()).toBe('Report Viewer');
  });

  it('puts a highlight nobody moved on the first row of the new list', async () => {
    const search = await open(described);
    type(search, 'trimomatic');
    await release();
    expect(search.highlighted()).toBe('Trimmomatic');
  });

  it('keeps finding exact names when it could not be loaded, and tells it once', async () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const search = await open(plain);
    type(search, 'trimomatic');
    press(search, 'Enter');
    await settle(fuse.refuse);
    expect(notifyCodeLoadFailure).toHaveBeenCalledTimes(1);
    expect(screen.getByText(nothing)).toBeInTheDocument();
    expect(search.added).not.toHaveBeenCalled();

    type(search, 'fastqc');
    expect(search.rows()).toEqual(['FastQC']);
    press(search, 'Enter');
    expect(search.addedIds()).toEqual(['fastqc']);
    expect(fuse.loads).toBe(1);
    errors.mockRestore();
  });
});

describe('the highlight of the command palette when the query changes', () => {
  it('is on the first row again, also when the query comes back before the matcher', async () => {
    const search = await openPalette(described);
    type(search, 'trimomatic');
    press(search, 'ArrowDown');
    type(search, 'trimomati');
    type(search, 'trimomatic');
    expect(search.highlighted()).toBe('Log Viewer');
    await release();
    expect(search.rows()).toEqual(['Trimmomatic', 'Log Viewer', 'Report Viewer']);
    expect(search.highlighted()).toBe('Trimmomatic');
  });

  it('is on the first row of the new list', async () => {
    const search = await openPalette(described);
    await release();
    type(search, 'trimomatic');
    press(search, 'ArrowDown');
    expect(search.highlighted()).toBe('Log Viewer');
    type(search, 'viewer');
    expect(search.rows().length).toBeGreaterThanOrEqual(2);
    expect(search.highlighted()).toBe(search.rows()[0]);
  });

  it('stays where it was moved when only a blank is typed after the query', async () => {
    const search = await openPalette(described);
    type(search, 'trimomatic');
    press(search, 'ArrowDown');
    type(search, 'trimomatic ');
    expect(search.highlighted()).toBe('Report Viewer');
  });
});

describe('the command palette when the typo matcher could not be loaded', () => {
  const notice = () => screen.queryByRole('alert');
  let errors: ReturnType<typeof vi.spyOn>;
  beforeEach(() => { errors = vi.spyOn(console, 'error').mockImplementation(() => undefined); });
  afterEach(() => { errors.mockRestore(); });

  it('says so itself, with Reload, while there is a query', async () => {
    const search = await openPalette(plain);
    type(search, 'fastqc');
    expect(notice()).toBeNull();
    await settle(fuse.refuse);
    expect(screen.getByRole('dialog')).toContainElement(notice());
    expect(notice()).toHaveTextContent('This part of the editor could not be loaded');
    expect(within(notice()!).getByRole('button', { name: 'Reload' })).toBeInTheDocument();
    type(search, '');
    expect(notice()).toBeNull();
  });

  it('runs no command with the keys that press Reload', async () => {
    const search = await openPalette(plain);
    type(search, 'fastqc');
    await settle(fuse.refuse);
    const reload = within(notice()!).getByRole('button', { name: 'Reload' });
    // true: the key is left to the browser, which presses the button with it.
    expect(fireEvent.keyDown(reload, { key: 'Enter' })).toBe(true);
    expect(fireEvent.keyDown(reload, { key: ' ' })).toBe(true);
    expect(search.added).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('says nothing in a palette for the snippets, whose search does not use it', async () => {
    const search = await openPalette(plain);
    const { openCommandPalette } = await import('../state/commandPalette');
    const { SNIPPET_PROVIDER_ID } = await import('../commands/snippetPaletteProvider');
    search.close();
    act(() => openCommandPalette(SNIPPET_PROVIDER_ID));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'fastqc' } });
    await settle(fuse.refuse);
    expect(notice()).toBeNull();
  });
});

describe('the Nodes panel while the typo matcher loads', () => {
  it('keeps its list busy until the matches are complete', async () => {
    const search = await openNodesPanel(described);
    const list = () => document.querySelector('.node-library-results');
    expect(list()).toHaveAttribute('aria-busy', 'false');
    type(search, 'trimomatic');
    expect(list()).toHaveAttribute('aria-busy', 'true');
    await release();
    expect(list()).toHaveAttribute('aria-busy', 'false');
  });

  it('is asked for before the first letter', async () => {
    const search = await openNodesPanel(plain);
    await vi.waitFor(() => expect(fuse.loads).toBe(1));
    expect(search.box).toHaveValue('');
  });
});

describe('the Tool Atlas while the typo matcher loads', () => {
  it('asks for it with the first letter and gives no count of 0 before it is there', async () => {
    await import('../i18n');
    const { default: ToolAtlas } = await import('../components/modals/ToolAtlas');
    const builtin = Object.fromEntries(Object.entries(plain).map(([id, meta]) => [id, { ...meta, builtin: true }]));
    render(<ToolAtlas objectInfo={builtin} onAddNode={vi.fn()} onClose={vi.fn()} />);
    const count = () => document.querySelector('.atlas-list-count')?.textContent;
    const results = () => titles('.atlas-result strong');
    expect(results()).toHaveLength(3);
    expect(fuse.loads).toBe(0);

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: 'trimomatic' } });
    expect(results()).toEqual([]);
    expect(count()).toBe('');
    expect(document.querySelector('.atlas-results')).toBeEmptyDOMElement();

    await release();
    expect(results()).toEqual(['Trimmomatic']);
    expect(count()).toMatch(/1/);
    fireEvent.change(box, { target: { value: 'zzzz-nothing' } });
    expect(count()).toMatch(/0/);
    expect(document.querySelector('.atlas-results p')).not.toBeNull();
  });
});

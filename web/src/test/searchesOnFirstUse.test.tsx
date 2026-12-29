// The command palette's body, Quick Add's search and the node search behind
// them are one part that loads on first use. Every case starts with fresh
// modules and holds that part back until release() lets it arrive (or
// refuse() makes it fail); what is typed meanwhile must act once, on the list
// it would have acted on.
import { StrictMode, type ReactNode } from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: vi.fn(() => Promise.reject(new Error('offline'))),
}));
const notifyCodeLoadFailure = vi.hoisted(() => vi.fn(() => true));
vi.mock('../utils/codeLoadNotice', () => ({ notifyCodeLoadFailure }));

interface HeldFile { loads: number; arrive: () => void; refuse: () => void }
const PART = '../features/nodeSearch/nodeSearches';
const files: Record<'part' | 'fuse', HeldFile> = {
  part: { loads: 0, arrive: () => {}, refuse: () => {} },
  fuse: { loads: 0, arrive: () => {}, refuse: () => {} },
};

function hold(file: HeldFile, path: string) {
  file.loads = 0;
  const arrived = new Promise<void>((resolve, reject) => {
    file.arrive = resolve;
    file.refuse = () => reject(new TypeError(`Failed to fetch dynamically imported module: ${path}`));
  });
  arrived.catch(() => undefined);
  vi.doMock(path, async importOriginal => {
    file.loads += 1;
    await arrived;
    return importOriginal();
  });
}

const searchesModule = () => import('../features/nodeSearch/searchesOnFirstUse');

/** Ends the wait for the part and lets the editor draw what follows. */
async function settle(end: () => void) {
  const { loadNodeSearches } = await searchesModule();
  await act(async () => {
    end();
    await loadNodeSearches().catch(() => undefined);
  });
}
const release = () => settle(files.part.arrive);
const refuse = () => settle(files.part.refuse);
async function releaseFuse() {
  const { loadFuzzyMatcher } = await import('../features/nodeSearch/fuzzyMatcher');
  await act(async () => {
    files.fuse.arrive();
    await loadFuzzyMatcher();
  });
}

let errors: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.resetModules();
  // What was added before ranks higher.
  localStorage.clear();
  notifyCodeLoadFailure.mockClear();
  errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
  Element.prototype.scrollIntoView = vi.fn();
  hold(files.part, PART);
  hold(files.fuse, 'fuse.js');
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  errors.mockRestore();
  vi.doUnmock(PART);
  vi.doUnmock('fuse.js');
  document.body.replaceChildren();
});

function node(id: string, display_name: string): NodeMetadata {
  return { id, display_name, category: 'read_preprocessing', description: '' };
}
// "viewer" lists three rows in this order, and no command.
const catalogue: ObjectInfo = Object.fromEntries([
  node('fastqc', 'FastQC'), node('trimmomatic', 'Trimmomatic'),
  node('viewer_a', 'Viewer A'), node('viewer_b', 'Viewer B'), node('viewer_c', 'Viewer C'),
].map(meta => [meta.id, meta]));

interface Search {
  added: ReturnType<typeof vi.fn>;
  open: () => void;
  close: () => void;
}

const wrap = (strict: boolean, children: ReactNode) => (strict ? <StrictMode>{children}</StrictMode> : children);

async function mountPalette(strict = false): Promise<Search> {
  const { installTestCommands } = await import('./helpers/commands');
  const { CommandPaletteHost } = await import('../components/ui/CommandPalette');
  const { openCommandPalette, closeCommandPalette } = await import('../state/commandPalette');
  const added = vi.fn();
  installTestCommands({ services: { nodeCatalog: () => catalogue, addNode: added } });
  render(wrap(strict, <CommandPaletteHost />));
  return { added, open: () => act(() => openCommandPalette()), close: () => act(() => closeCommandPalette()) };
}

async function mountQuickAdd(strict = false): Promise<Search> {
  await import('../i18n');
  const { default: QuickAdd } = await import('../components/canvas/QuickAdd');
  const { openQuickAdd, closeQuickAdd } = await import('../features/canvasInput/quickAdd');
  const added = vi.fn();
  render(wrap(strict,
    <ReactFlowProvider><QuickAdd objectInfo={catalogue} hostRef={{ current: null }} onAdd={added} /></ReactFlowProvider>));
  return {
    added,
    open: () => act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 } })),
    close: () => act(() => closeQuickAdd()),
  };
}

const titles = (selector: string) => [...document.querySelectorAll(selector)].map(row => (row.textContent ?? '').replace(/^Add /, ''));

interface Kind {
  mount: (strict?: boolean) => Promise<Search>;
  /** The box, waiting or not. */
  input: string;
  /** What only the search itself has. */
  arrived: string;
  highlight: string;
  rows: string;
  /** What carries is-pending and is-carried-on. */
  frame: string;
}
const KINDS: [string, Kind][] = [
  ['the command palette', {
    mount: mountPalette, input: '.bn-ui-command-input', arrived: '.bn-ui-command-list', frame: '.bn-ui-command',
    rows: '.bn-ui-command-label', highlight: '[data-active="true"] .bn-ui-command-label',
  }],
  ['Quick Add', {
    mount: mountQuickAdd, input: '.quick-add-input', arrived: '.quick-add-list', frame: '.quick-add',
    rows: '.quick-add-option-title', highlight: '[aria-selected="true"] .quick-add-option-title',
  }],
];

const at = (selector: string) => document.querySelector<HTMLElement>(selector);
const typeIn = (selector: string, value: string) => fireEvent.change(at(selector)!, { target: { value } });
const pressIn = (selector: string, ...keys: string[]) => keys.forEach(key => fireEvent.keyDown(at(selector)!, { key }));
const addedIds = (search: Search) => search.added.mock.calls.map(call => call[0].id);
const later = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });

describe.each(KINDS)('%s before its search is there', (_name, kind) => {
  const type = (value: string) => typeIn(kind.input, value);
  const press = (...keys: string[]) => pressIn(kind.input, ...keys);
  const highlighted = () => titles(kind.highlight)[0] ?? null;

  it('loads nothing while closed, asks for the part at the first opening, and not again', async () => {
    const search = await kind.mount();
    expect(files.part.loads).toBe(0);
    search.open();
    await vi.waitFor(() => expect(files.part.loads).toBe(1));
    expect(at(kind.arrived)).toBeNull();
    search.close();
    search.open();
    await release();
    expect(at(kind.arrived)).not.toBeNull();
    search.close();
    search.open();
    await later();
    expect(files.part.loads).toBe(1);
  });

  it('keeps the text that is typed, with the focus in the box', async () => {
    const search = await kind.mount();
    search.open();
    expect(at(kind.input)).toHaveFocus();
    type('viewer');
    await release();
    expect(at(kind.arrived)).not.toBeNull();
    expect(at(kind.input)).toHaveValue('viewer');
    expect(at(kind.input)).toHaveFocus();
    expect((at(kind.input) as HTMLInputElement).selectionStart).toBe('viewer'.length);
    expect(titles(kind.rows)).toEqual(['Viewer A', 'Viewer B', 'Viewer C']);
    expect(highlighted()).toBe('Viewer A');
    expect(search.added).not.toHaveBeenCalled();
  });

  it.each([false, true])('acts once on Enter when the part arrives (StrictMode: %s)', async strict => {
    const search = await kind.mount(strict);
    search.open();
    type('fastqc');
    press('Enter', 'Enter');
    expect(search.added).not.toHaveBeenCalled();
    await release();
    expect(addedIds(search)).toEqual(['fastqc']);
    expect(at(kind.input)).toBeNull();
    await later();
    expect(search.added).toHaveBeenCalledTimes(1);
  });

  it.each([false, true])('waits with Enter on a typo for the typo matcher too (StrictMode: %s)', async strict => {
    const search = await kind.mount(strict);
    search.open();
    type('trimomatic');
    press('Enter');
    await release();
    expect(search.added).not.toHaveBeenCalled();
    expect(at(kind.input)).toHaveValue('trimomatic');
    await releaseFuse();
    expect(addedIds(search)).toEqual(['trimmomatic']);
    await later();
    expect(search.added).toHaveBeenCalledTimes(1);
  });

  it.each<[string, string[], string, boolean]>([
    ['Down', ['ArrowDown'], 'viewer_b', false],
    ['Down', ['ArrowDown'], 'viewer_b', true],
    ['Up', ['ArrowUp'], 'viewer_c', false],
    ['Up', ['ArrowUp'], 'viewer_c', true],
    ['Down four times', ['ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowDown'], 'viewer_b', false],
    ['Down, Down, Up', ['ArrowDown', 'ArrowDown', 'ArrowUp'], 'viewer_b', false],
  ])('acts once on the row that %s and then Enter choose (%s, %s, StrictMode: %s)', async (_keys, arrows, id, strict) => {
    const search = await kind.mount(strict);
    search.open();
    type('viewer');
    press(...arrows, 'Enter');
    await release();
    expect(addedIds(search)).toEqual([id]);
    await later();
    expect(search.added).toHaveBeenCalledTimes(1);
  });

  it.each([false, true])('moves the highlight by the arrow keys that were pressed (StrictMode: %s)', async strict => {
    const search = await kind.mount(strict);
    search.open();
    type('viewer');
    press('ArrowDown');
    await release();
    expect(highlighted()).toBe('Viewer B');
    // The typo matcher lists again; the highlight stays on its row.
    await releaseFuse();
    expect(highlighted()).toBe('Viewer B');
    expect(search.added).not.toHaveBeenCalled();
    press('ArrowDown');
    expect(highlighted()).toBe('Viewer C');
  });

  it('forgets the arrow keys when the text changes', async () => {
    const search = await kind.mount();
    search.open();
    type('view');
    press('ArrowDown', 'ArrowDown');
    type('viewer');
    await release();
    expect(highlighted()).toBe('Viewer A');
  });

  it.each<[string, (search: Search) => void]>([
    ['the text was changed', () => type('viewe')],
    ['an arrow key was pressed after it', () => press('ArrowDown')],
    ['the search was closed', search => search.close()],
    ['Escape was pressed', () => press('Escape')],
  ])('forgets Enter when %s', async (_what, change) => {
    const search = await kind.mount();
    search.open();
    type('viewer');
    press('Enter');
    change(search);
    await release();
    await releaseFuse();
    await later();
    expect(search.added).not.toHaveBeenCalled();
  });

  it('does nothing on Enter in an empty box', async () => {
    const search = await kind.mount();
    search.open();
    press('Enter');
    type('  ');
    press('Enter');
    await release();
    await releaseFuse();
    expect(at(kind.arrived)).not.toBeNull();
    expect(search.added).not.toHaveBeenCalled();
  });

  it('waits for an input method to finish, and takes a last change the browser does not report', async () => {
    const search = await kind.mount();
    search.open();
    const box = at(kind.input) as HTMLInputElement;
    fireEvent.compositionStart(box);
    await release();
    expect(at(kind.input)).toBe(box);
    expect(at(kind.arrived)).toBeNull();
    // Enter ends the composition; it is not the person's Enter on the search.
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    box.value = 'viewer';
    fireEvent.compositionEnd(box);
    expect(at(kind.arrived)).not.toBeNull();
    expect(at(kind.input)).toHaveValue('viewer');
    expect(at(kind.input)).toHaveFocus();
    expect(search.added).not.toHaveBeenCalled();
  });

  it('keeps the caret when the press lands beside the text', async () => {
    const search = await kind.mount();
    search.open();
    const spinner = at(`${kind.frame} .bn-ui-spinner`)!;
    expect(fireEvent.mouseDown(spinner)).toBe(false);
    expect(fireEvent.mouseDown(at(kind.input)!)).toBe(true);
    fireEvent.pointerDown(spinner);
    expect(at(kind.input)).toHaveFocus();
  });

  it('shows nothing for 0.4 seconds, then the box, which the search replaces without an entry animation', async () => {
    const search = await kind.mount();
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    search.open();
    expect(at(kind.frame)).toHaveClass('is-pending');
    act(() => { vi.advanceTimersByTime(399); });
    expect(at(kind.frame)).toHaveClass('is-pending');
    act(() => { vi.advanceTimersByTime(1); });
    expect(at(kind.frame)).not.toHaveClass('is-pending');
    expect(screen.getByRole('status', { name: 'Loading...' })).toBeInTheDocument();
    vi.useRealTimers();
    await release();
    expect(at(kind.arrived)).not.toBeNull();
    expect(at(kind.frame)).toHaveClass('is-carried-on');
  });

  it('animates in as usual when the waiting box was never seen', async () => {
    const search = await kind.mount();
    search.open();
    await release();
    expect(at(kind.frame)).not.toHaveClass('is-carried-on');
  });

  it('is closed by Escape, and a part that arrives afterwards opens nothing', async () => {
    const search = await kind.mount();
    search.open();
    press('Escape');
    expect(at(kind.input)).toBeNull();
    await release();
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('is drawn in the commit that opens it once the part is there', async () => {
    const search = await kind.mount();
    await release();
    const waited: Element[] = [];
    const observer = new MutationObserver(() => undefined);
    observer.observe(document.body, { childList: true, subtree: true });
    search.open();
    for (const record of observer.takeRecords()) {
      for (const added of record.addedNodes) {
        if (added instanceof Element && (added.matches('.is-pending') || added.querySelector('.is-pending'))) waited.push(added);
      }
    }
    observer.disconnect();
    expect(waited).toEqual([]);
    expect(at(kind.arrived)).not.toBeNull();
    expect(at(kind.input)).toHaveFocus();
  });

  it('says with Reload that the part cannot be loaded, once, and closes', async () => {
    const unhandled = vi.fn();
    process.on('unhandledRejection', unhandled);
    const search = await kind.mount(true);
    search.open();
    type('fastqc');
    press('Enter');
    await refuse();
    await later();
    process.off('unhandledRejection', unhandled);
    expect(notifyCodeLoadFailure).toHaveBeenCalledTimes(1);
    expect(at(kind.input)).toBeNull();
    expect(search.added).not.toHaveBeenCalled();
    expect(unhandled).not.toHaveBeenCalled();
  });

  it('says nothing when it was closed before the part failed', async () => {
    const search = await kind.mount();
    search.open();
    search.close();
    await refuse();
    expect(notifyCodeLoadFailure).not.toHaveBeenCalled();
  });
});

describe('the waiting command palette', () => {
  it('keeps keys and clicks from the workflow, and gives the focus back', async () => {
    const { installTestCommands } = await import('./helpers/commands');
    const { CommandPaletteHost } = await import('../components/ui/CommandPalette');
    const { openCommandPalette } = await import('../state/commandPalette');
    const { services } = installTestCommands({ services: { nodeCatalog: () => catalogue } });
    // jsdom lays nothing out; without a box nothing counts as able to take the focus.
    const boxes = vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([new DOMRect()] as unknown as DOMRectList);
    const pageKeys = vi.fn();
    render(<><button type="button" onKeyDown={pageKeys}>A node</button><CommandPaletteHost /></>);
    const behind = screen.getByRole('button', { name: 'A node' });
    behind.focus();
    act(() => openCommandPalette());

    const box = at('.bn-ui-command-input')!;
    for (const target of [box, behind, document.body]) {
      fireEvent.keyDown(target, { key: 'Delete', code: 'Delete' });
      fireEvent.keyDown(target, { key: 'z', code: 'KeyZ', ctrlKey: true });
    }
    expect(pageKeys).not.toHaveBeenCalled();
    expect(services.undo).not.toHaveBeenCalled();
    expect(box).toHaveFocus();
    expect(document.querySelector('.modal-overlay > .is-pending')).not.toBeNull();

    await release();
    expect(at('.bn-ui-command-input')).toHaveFocus();
    pressIn('.bn-ui-command-input', 'Escape');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(behind).toHaveFocus();
    boxes.mockRestore();
  });

  it('gives the focus back when Escape closes it before the part is there', async () => {
    const search = await mountPalette(true);
    const behind = document.body.appendChild(document.createElement('button'));
    behind.focus();
    search.open();
    expect(at('.bn-ui-command-input')).toHaveFocus();
    pressIn('.bn-ui-command-input', 'Escape');
    expect(behind).toHaveFocus();
  });

  it('is closed by a press on what lies behind it', async () => {
    const search = await mountPalette();
    search.open();
    fireEvent.mouseDown(at('.modal-overlay')!);
    fireEvent.click(at('.modal-overlay')!);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('opened for the snippets, asks for a snippet', async () => {
    await mountPalette();
    const { openCommandPalette } = await import('../state/commandPalette');
    const { SNIPPET_PROVIDER_ID } = await import('../commands/snippetPaletteProvider');
    act(() => openCommandPalette(SNIPPET_PROVIDER_ID));
    expect(at('.bn-ui-command-input')).toHaveAttribute('placeholder', 'Search snippets...');
    await release();
    expect(at('.bn-ui-command-input')).toHaveAttribute('placeholder', 'Search snippets...');
  });
});

describe('the waiting Quick Add', () => {
  it('is closed by a press elsewhere, not by one on itself', async () => {
    const search = await mountQuickAdd();
    search.open();
    act(() => { fireEvent.pointerDown(at('.quick-add-input')!); });
    expect(at('.quick-add')).not.toBeNull();
    act(() => { fireEvent.pointerDown(document.body); });
    expect(at('.quick-add')).toBeNull();
  });

  it('is closed when the focus moves elsewhere', async () => {
    const search = await mountQuickAdd();
    const other = document.body.appendChild(document.createElement('button'));
    search.open();
    vi.spyOn(document, 'hasFocus').mockReturnValue(true);
    act(() => other.focus());
    await vi.waitFor(() => expect(at('.quick-add')).toBeNull());
  });

  it('keeps its keys from the canvas shortcuts', async () => {
    const search = await mountQuickAdd();
    search.open();
    const pageKeys = vi.fn();
    window.addEventListener('keydown', pageKeys);
    pressIn('.quick-add-input', 'Delete', 'z', 'ArrowDown', 'Tab', 'Enter');
    window.removeEventListener('keydown', pageKeys);
    expect(pageKeys).not.toHaveBeenCalled();
    expect(at('.quick-add-input')).toHaveFocus();
  });

  it('keeps the link that was let go of: the node is wired to it', async () => {
    const port = (type: string) => ({ input_types: { required: { bam: { type } } }, return_names: ['bam'], return_types: [type] });
    const objectInfo: ObjectInfo = {
      sort_bam: { ...node('sort_bam', 'Sort BAM'), ...port('BAM') },
      index_bam: { ...node('index_bam', 'Index BAM'), ...port('BAM') },
      index_text: { ...node('index_text', 'Index Text'), ...port('TEXT') },
    };
    const nodes: WorkflowNode[] = [{ id: 'first', type: 'sort_bam', position: [0, 0], params: {}, ui: { title: 'First' } }];
    await import('../i18n');
    const { default: WorkflowCanvas } = await import('../components/canvas/WorkflowCanvas');
    const { openQuickAdd } = await import('../features/canvasInput/quickAdd');
    const onNodesChange = vi.fn();
    const onEdgesChange = vi.fn();
    render(<WorkflowCanvas nodes={nodes} edges={[]} objectInfo={objectInfo}
      workflowId="first-search" workflowName="First search" onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
      onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />);
    await screen.findByText('First');
    act(() => openQuickAdd({
      flow: { x: 400, y: 100 }, screen: { x: 400, y: 100 },
      pending: { nodeId: 'first', handleId: 'bam', handleType: 'source', dataType: 'BAM' },
    }));
    typeIn('.quick-add-input', 'index');
    pressIn('.quick-add-input', 'Enter');
    await release();

    expect(onNodesChange).toHaveBeenCalledTimes(1);
    const added = (onNodesChange.mock.calls[0][0] as WorkflowNode[])[1];
    expect(added).toMatchObject({ type: 'index_bam' });
    const edges = onEdgesChange.mock.calls[0][0] as WorkflowEdge[];
    expect(edges).toHaveLength(1);
    expect(edges[0]).toMatchObject({ from: { node: 'first', output: 'bam' }, to: { node: added.id, input: 'bam' } });
  });
});

describe('loading the searches ahead', () => {
  /** Runs what the browser would run when it is idle. */
  function idle() {
    const waiting: (() => void)[] = [];
    vi.stubGlobal('requestIdleCallback', vi.fn((callback: () => void) => waiting.push(callback)));
    return () => waiting.splice(0).forEach(callback => callback());
  }

  it('waits until the browser is idle, and the first opening asks no second time', async () => {
    const runIdle = idle();
    const { loadNodeSearchesWhenIdle } = await searchesModule();
    loadNodeSearchesWhenIdle();
    await later();
    expect(files.part.loads).toBe(0);
    runIdle();
    await vi.waitFor(() => expect(files.part.loads).toBe(1));
    const search = await mountPalette();
    search.open();
    await release();
    expect(at('.bn-ui-command-list')).not.toBeNull();
    expect(files.part.loads).toBe(1);
  });

  it('uses a timer in a browser without idle callbacks', async () => {
    const { loadNodeSearchesWhenIdle } = await searchesModule();
    vi.stubGlobal('requestIdleCallback', undefined);
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    loadNodeSearchesWhenIdle();
    vi.advanceTimersByTime(999);
    expect(vi.getTimerCount()).toBe(1);
    vi.advanceTimersByTime(1);
    vi.useRealTimers();
    await vi.waitFor(() => expect(files.part.loads).toBe(1));
  });

  it('logs a failure and tells nobody; the next opening tells it', async () => {
    const unhandled = vi.fn();
    process.on('unhandledRejection', unhandled);
    const runIdle = idle();
    const { loadNodeSearchesWhenIdle } = await searchesModule();
    loadNodeSearchesWhenIdle();
    runIdle();
    await vi.waitFor(() => expect(files.part.loads).toBe(1));
    files.part.refuse();
    await later();
    process.off('unhandledRejection', unhandled);
    expect(errors.mock.calls.filter((call: unknown[]) => call.some(part => String(part).includes('nodeSearch.load')))).toHaveLength(1);
    expect(notifyCodeLoadFailure).not.toHaveBeenCalled();
    expect(unhandled).not.toHaveBeenCalled();

    const search = await mountQuickAdd();
    search.open();
    await vi.waitFor(() => expect(notifyCodeLoadFailure).toHaveBeenCalledTimes(1));
    expect(at('.quick-add')).toBeNull();
  });
});

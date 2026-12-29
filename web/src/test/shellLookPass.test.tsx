import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { executeCommand, getCommand } from '../commands/registry';
import AppMenu from '../components/layout/AppMenu';
import { workflowNodeCount } from '../components/layout/console/ConsoleLogTree';
import MiddlePath, { shortenPath } from '../components/layout/runs/MiddlePath';
import RunFilters from '../components/layout/runs/RunFilters';
import RunButton from '../components/layout/RunButton';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import type { TemplateCardInfo } from '../features/templates/templateList';
import { matchTier } from '../components/panels/TemplatesPanel';
import { createRunFeedback, type RunFeedback } from '../features/runFeedback/runFeedback';
import i18n, { setLanguage } from '../i18n';
import { formatKeybinding } from '../state/keybindings';
import type { NotificationOptions } from '../state/notifications';
import type { RunRecord } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

// The stylesheets are read as text: the test environment does not apply them, and what is
// checked is the rule that gives the layout its behaviour (measured in the browser specs).
const readCss = (name: string) => readFileSync(resolve(process.cwd(), 'src/styles/ux', name), 'utf8');
const runsCss = readCss('runs.css');
const runButtonCss = readCss('run-button.css');

const flushFrames = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });

/** The declarations of the first rule whose selector is exactly `selector`. */
function rule(css: string, selector: string): string {
  const escaped = selector.replace(/[.[\]()*+?^$|\\]/g, '\\$&');
  const match = new RegExp(`(?:^|[}/])\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(css);
  expect(match, `no rule for ${selector}`).not.toBeNull();
  return match![1];
}

function run(run_id: string, status: RunRecord['status']): RunRecord {
  return { run_id, status, workflow_name: run_id, node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {} };
}

describe('the Runs status filters', () => {
  beforeEach(async () => { await setLanguage('es'); });
  afterEach(async () => { await setLanguage('en'); });

  it('form rows of three and never cut a chip with an ellipsis', () => {
    expect(rule(runsCss, '.run-filters')).toMatch(/display:\s*grid/);
    expect(rule(runsCss, '.run-filters')).toMatch(/grid-template-columns:\s*repeat\(3, minmax\(max-content, 1fr\)\)/);
    const chip = rule(runsCss, '.run-filter');
    expect(chip).toMatch(/white-space:\s*nowrap/);
    expect(chip).not.toMatch(/overflow|text-overflow/);
    expect(runsCss).not.toMatch(/\.run-filter-label/);
  });

  it('carry their whole word and count in Spanish, two-digit counts included', () => {
    const runs = [
      ...Array.from({ length: 12 }, (_, index) => run(`done-${index}`, 'completed')),
      ...Array.from({ length: 10 }, (_, index) => run(`bad-${index}`, 'error')),
      run('now', 'running'),
      run('stopped', 'cancelled'),
    ];
    render(<RunFilters runs={runs} value="all" onChange={() => undefined} t={i18n.t as TFunction} />);
    const labels = screen.getAllByRole('radio').map(radio => radio.textContent);
    expect(labels).toEqual([
      `${i18n.t('runsDrawer.filters.all')} 24`,
      `${i18n.t('runsDrawer.filters.running')} 1`,
      `${i18n.t('runsDrawer.filters.finished')} 12`,
      `${i18n.t('runsDrawer.filters.failed')} 10`,
      `${i18n.t('runsDrawer.filters.cancelled')} 1`,
    ]);
    // Words, not stubs: nothing in the label is a truncation of a longer word.
    for (const label of labels) expect(label).not.toMatch(/…|\.\.\./);
  });
});

describe('a path on one line', () => {
  const path = String.raw`C:\Users\researcher\BioNodulo\workspace\runs\Run_20261124_192624_c9ff95`;

  it('keeps the whole path for hover and for reading; what is drawn over it is hidden from a screen reader', () => {
    render(<MiddlePath path={path} className="run-detail-folder-path" />);
    const box = screen.getByTitle(path);
    expect(box).toHaveClass('middle-path', 'run-detail-folder-path');
    expect(box.querySelector('.middle-path-full')?.textContent).toBe(path);
    expect(box.querySelector('.middle-path-shown')).toHaveAttribute('aria-hidden', 'true');
  });

  it('is cut in one place: whole folders first, then the middle of the last one, whose start and end stay', () => {
    expect(shortenPath(path, path.length)).toBe(path);
    // Not "C:\Users\res…": the front ends where a folder ends.
    const folders = shortenPath(path, 40);
    expect(folders).toBe(String.raw`C:\Users\…\Run_20261124_192624_c9ff95`);
    expect(shortenPath(path, 50)).toBe(String.raw`C:\Users\researcher\…\Run_20261124_192624_c9ff95`);
    expect(shortenPath(path, 27)).toBe('…Run_20261124_192624_c9ff95');
    const last = shortenPath(path, 20);
    expect(last).toBe('Run_20…192624_c9ff95');
    expect(last).toHaveLength(20);
    expect(last.startsWith('Run_')).toBe(true);
    expect(last.endsWith('c9ff95')).toBe(true);
    for (const room of [1, 2, 10, 27, 28, 29, 60]) {
      const shown = shortenPath(path, room);
      expect(shown.length, String(room)).toBeLessThanOrEqual(Math.max(room, 1));
      expect(shown.split('…').length - 1, String(room)).toBe(1);
    }
    expect(shortenPath('run-7', 4)).toBe('r…-7');
  });
});

describe('the console run group', () => {
  it('counts the nodes of the workflow, not the queue and engine steps', () => {
    const group = (nodeIds: string[]) => ({
      runId: 'r1',
      lineCount: 13,
      nodes: nodeIds.map(nodeId => ({ nodeId, lines: [], finished: true, failed: false })),
    });
    expect(workflowNodeCount(group(['queue', 'engine', 'a', 'b', 'c', 'd']))).toBe(4);
    expect(workflowNodeCount(group(['queue', 'engine']))).toBe(0);
    expect(workflowNodeCount(group(['unknown', 'a']))).toBe(1);
  });

  it('says one line and one node in the singular, in both languages', async () => {
    expect(i18n.t('console.logGroupLines', { count: 1 })).toBe('1 line');
    expect(i18n.t('console.logGroupNodes', { count: 1 })).toBe('1 node');
    await setLanguage('es');
    expect(i18n.t('console.logGroupLines', { count: 1 })).toBe('1 línea');
    expect(i18n.t('console.logGroupNodes', { count: 4 })).toBe('4 nodos');
    await setLanguage('en');
  });
});

describe('the top bar while a run starts', () => {
  it('draws the Runs count on the button\'s corner, out of its layout, so no count moves the top bar', () => {
    expect(rule(runButtonCss, '.topbar .runs-button')).toMatch(/position:\s*relative/);
    expect(rule(runButtonCss, '.runs-button-badge')).toMatch(/position:\s*absolute/);
    expect(rule(runButtonCss, '.runs-button-badge[data-idle]')).toMatch(/visibility:\s*hidden/);
  });

  it('gives Run and Stop one width: each carries the other word to size itself', async () => {
    const commands = installTestCommands();
    try {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      const label = document.querySelector('.run-split-label');
      expect(label).toHaveTextContent('Run');
      expect(label).toHaveAttribute('data-sizer', 'Stop');
      expect(rule(runButtonCss, '.run-split-label::after')).toMatch(/content:\s*attr\(data-sizer\)/);
      expect(rule(runButtonCss, '.run-split-label::after')).toMatch(/visibility:\s*hidden/);
    } finally {
      commands.dispose();
    }
  });
});

describe('the failed run toast', () => {
  let feedback: RunFeedback;
  let shown: Map<string, NotificationOptions & { id: string }>;
  let showConsole: ReturnType<typeof vi.fn>;
  let showNode: ReturnType<typeof vi.fn>;
  let copied: string[];

  beforeEach(async () => {
    await setLanguage('en');
    vi.useFakeTimers();
    shown = new Map();
    copied = [];
    showConsole = vi.fn();
    showNode = vi.fn();
    feedback = createRunFeedback({
      t: () => i18n.t.bind(i18n) as TFunction,
      now: () => Date.now(),
      setTimer: (callback, ms) => setTimeout(callback, ms),
      clearTimer: handle => clearTimeout(handle as ReturnType<typeof setTimeout>),
      toasts: {
        notify: options => { shown.set(options.id!, { ...options, id: options.id! }); return options.id!; },
        update: (id, patch) => { const current = shown.get(id); if (current) shown.set(id, { ...current, ...patch, id }); },
        dismiss: id => { shown.delete(id); },
        isShown: id => shown.has(id),
      },
      runs: () => [],
      isOwn: () => true,
      copy: text => { copied.push(text); },
    });
    feedback.setHost({
      nodeTitle: nodeId => (nodeId === 'math' ? 'Math' : undefined),
      showNode,
      showResults: vi.fn(),
      showConsole,
    });
  });
  afterEach(() => {
    feedback.reset();
    vi.useRealTimers();
  });

  it('offers Show node, Show log and Copy error, and Show log opens the console on that run and node', () => {
    feedback.onSubmitted('r1', 'Calc');
    feedback.onRunEvent('queue_start', { run_id: 'r1' });
    feedback.onRunEvent('node_error', { run_id: 'r1', node_id: 'math', error: 'Execution failed for math: Division by zero' });
    feedback.onRunEvent('queue_error', { run_id: 'r1', error: 'Workflow failed' });
    feedback.onRunEvent('queue_finish', { run_id: 'r1', status: 'failed' });
    vi.advanceTimersByTime(10_000);

    const toast = [...shown.values()].find(candidate => candidate.tone === 'error')!;
    expect(toast.actions?.map(action => action.label)).toEqual(['Show node', 'Show log', 'Copy error']);
    toast.actions![0].onClick(toast.id);
    expect(showNode).toHaveBeenCalledWith('math', 'r1');
    toast.actions![1].onClick(toast.id);
    expect(showConsole).toHaveBeenCalledExactlyOnceWith('r1', 'math');
    toast.actions![2].onClick(toast.id);
    expect(copied).toEqual(['Division by zero']);
  });
});

describe('Settings navigation while searching', () => {
  afterEach(async () => { await setLanguage('en'); });

  async function open() {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    render(<SettingsPanel onClose={() => undefined} />);
  }
  const current = () => screen.getAllByRole('button').filter(button => button.getAttribute('aria-current') === 'page');

  it('marks the section of the first result, or none when nothing matches', async () => {
    await open();
    expect(current().map(button => button.textContent)).toEqual(['Appearance']);

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search settings' }), { target: { value: 'snap' } });
    expect(current().map(button => button.textContent)).toEqual(['Canvas']);

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search settings' }), { target: { value: 'zzzz-no-match' } });
    expect(current()).toEqual([]);
  });

  it('clears the search when a section is chosen, and shows that section', async () => {
    await open();
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search settings' }), { target: { value: 'snap' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cache' }));
    expect(screen.getByRole('searchbox', { name: 'Search settings' })).toHaveValue('');
    expect(current().map(button => button.textContent)).toEqual(['Cache']);
    expect(screen.getByText('Enable cache')).toBeInTheDocument();
  });

  it('writes every label in sentence case, in both languages', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Canvas' }));
    for (const label of ['Snap to grid', 'Show grid', 'Grid size', 'Lock viewport', 'Show controls', 'Debug overlay']) {
      expect(screen.getByText(label), label).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole('button', { name: 'Execution' }));
    for (const label of ['Parallel nodes', 'Queue history size', 'Cache fingerprint', 'Environment isolation', 'Command timeout (s)']) {
      expect(screen.getByText(label), label).toBeInTheDocument();
    }
    // One word for the colour scheme: Theme, here and in the menu.
    fireEvent.click(screen.getByRole('button', { name: 'Appearance' }));
    expect(screen.getByText('Theme')).toBeInTheDocument();
    expect(screen.queryByText(/palette/i)).not.toBeInTheDocument();
  });
});

describe('the application menu with nothing to act on', () => {
  let commands: TestCommands;
  const canvas = (selected: { nodes?: string[]; links?: string[]; frames?: string[] } = {}) => ({
    getSelectedNodeIds: () => selected.nodes ?? [],
    getSelectedLinkIds: () => selected.links ?? [],
    getSelectedFrameIds: () => selected.frames ?? [],
    actions: {},
  }) as unknown as WorkflowCanvasRef;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands({ canvas: canvas() });
    commands.services.canUndo.mockReturnValue(false);
    commands.services.canRedo.mockReturnValue(false);
  });
  afterEach(() => { commands.dispose(); });

  async function openSection(name: string): Promise<HTMLElement> {
    if (!screen.queryByRole('menu', { name: 'Menu' })) fireEvent.click(screen.getByRole('button', { name: 'Menu' }));
    const row = within(screen.getByRole('menu', { name: 'Menu' })).getByRole('menuitem', { name });
    row.focus();
    fireEvent.keyDown(row, { key: 'ArrowRight' });
    await flushFrames();
    return screen.getByRole('menu', { name });
  }
  const row = (menu: HTMLElement, name: string) => within(menu).getByRole('menuitem', { name });

  it('greys out what needs a selection or a history, and agrees with the palette and the key', async () => {
    render(<AppMenu />);
    const edit = await openSection('Edit');
    for (const name of ['Undo', 'Redo', 'Delete', 'Group selection', 'Ungroup', 'Bulk edit parameters (selection)...', 'Align and distribute']) {
      expect(row(edit, name), name).toBeDisabled();
    }
    expect(row(edit, 'Select all')).toBeEnabled();
    expect(row(edit, 'Add node…')).toBeEnabled();
    const run = await openSection('Run');
    expect(row(run, 'Run selected nodes')).toBeDisabled();
    expect(row(run, 'Run workflow')).toBeEnabled();

    // The command carries the same state, so the palette and the key do nothing either.
    for (const id of ['canvas.undo', 'canvas.redo', 'canvas.delete', 'canvas.group', 'canvas.ungroup', 'edit.bulkParams', 'workflow.runSelected']) {
      expect(getCommand(id), id).toBeDefined();
      await expect(executeCommand(id), id).resolves.toBe(false);
    }
  });

  it('turns them on with a selection, a link to delete, a frame to dissolve and steps in the history', async () => {
    const services = commands.services;
    services.canUndo.mockReturnValue(true);
    services.canRedo.mockReturnValue(true);
    act(() => commands.setContext({ hasSelection: true, canvas: canvas({ nodes: ['a', 'b'], frames: ['f'] }) }));
    render(<AppMenu />);
    const edit = await openSection('Edit');
    for (const name of ['Undo', 'Redo', 'Delete', 'Group selection', 'Ungroup', 'Bulk edit parameters (selection)...', 'Align and distribute']) {
      expect(row(edit, name), name).toBeEnabled();
    }
    const run = await openSection('Run');
    expect(row(run, 'Run selected nodes')).toBeEnabled();
  });

  it('lets Delete act on a selected link alone, and Ungroup only on a selected frame', async () => {
    act(() => commands.setContext({ canvas: canvas({ links: ['e1'] }) }));
    const deleteCommand = getCommand('canvas.delete')!;
    expect(deleteCommand.enabled?.({ hasSelection: false, canvas: canvas({ links: ['e1'] }) } as never)).toBe(true);
    expect(getCommand('canvas.ungroup')!.enabled?.({ canvas: canvas({ nodes: ['a'] }) } as never)).toBe(false);
    expect(getCommand('canvas.ungroup')!.enabled?.({ canvas: canvas({ nodes: ['a', 'f'], frames: ['f'] }) } as never)).toBe(true);
  });

  it('shows an icon on every row of a menu or on none', async () => {
    render(<AppMenu />);
    for (const name of ['File', 'Edit', 'View', 'Run', 'Help']) {
      const menu = await openSection(name);
      const rows = Array.from(menu.querySelectorAll(':scope > .bio-context-row > button'))
        .filter(button => button.getAttribute('role') === 'menuitem');
      const withIcon = rows.filter(button => button.querySelector('.bio-context-item-icon svg'));
      expect(withIcon.length === 0 || withIcon.length === rows.length, `${name}: ${withIcon.length} of ${rows.length} rows have an icon`).toBe(true);
    }
  });

  it('names the same things the same way in every menu', async () => {
    render(<AppMenu />);
    const file = await openSection('File');
    expect(row(file, 'Settings')).toBeInTheDocument();
    expect(within(file).queryByRole('menuitem', { name: /^Toggle settings/ })).not.toBeInTheDocument();
    const view = await openSection('View');
    expect(row(view, 'Fit view')).toBeInTheDocument();
    expect(within(view).queryByRole('menuitem', { name: /Fit all nodes/ })).not.toBeInTheDocument();
    const run = await openSection('Run');
    expect(row(run, 'Run on cloud')).toBeInTheDocument();
  });
});

describe('Spanish wording', () => {
  afterEach(async () => { await setLanguage('en'); });

  it('spells the Delete key as the keyboard does, and leaves modifiers alone', async () => {
    await setLanguage('es');
    expect(formatKeybinding('Delete')).toBe('Supr');
    expect(formatKeybinding('Ctrl+Shift+Z')).toBe('Ctrl+Shift+Z');
    await setLanguage('en');
    expect(formatKeybinding('Delete')).toBe('Delete');
  });

  it('adds a node with one verb on the start card, in the menu and in the quick add', async () => {
    await setLanguage('es');
    const verbs = [
      i18n.t('emptyCanvas.addNode'),
      i18n.t('commandPalette.commands.canvas.quickAdd'),
      i18n.t('nodePalette.addNode'),
      i18n.t('quickAdd.title'),
    ];
    for (const text of verbs) expect(text, text).toMatch(/^Añadir /);
  });
});

describe('the templates search', () => {
  const card = (patch: Partial<TemplateCardInfo>): TemplateCardInfo => ({
    id: 'x', name: 'Template', filename: 'x.json', category: 'Other', tags: [], tools: [], description: '', node_count: 3,
    ...patch,
  }) as TemplateCardInfo;

  it('ranks a template that names the search above one that only mentions it', () => {
    const named = card({ name: 'RNA-Seq Pipeline' });
    const tagged = card({ name: 'Differential Expression', tags: ['rna-seq'] });
    const mentioned = card({ name: 'CRISPR Editing', description: 'Guide RNA design and screening' });
    expect(matchTier(named, 'rna')).toBe(0);
    expect(matchTier(tagged, 'rna')).toBe(1);
    expect(matchTier(mentioned, 'rna')).toBe(2);
    expect(matchTier(mentioned, '')).toBe(0);
  });
});

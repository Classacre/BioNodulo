import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { registerPaletteProvider, type PaletteProvider } from '../commands/paletteProviders';
import { registerCommands, type Command } from '../commands/registry';
import { CommandPaletteHost } from '../components/ui/CommandPalette';
import Icon from '../components/ui/Icon';
import { loadFuzzyMatcher } from '../features/nodeSearch/fuzzyMatcher';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { setLanguage } from '../i18n';
import {
  COMMAND_GROUPS,
  closeCommandPalette,
  isCommandPaletteOpen,
  openCommandPalette,
} from '../state/commandPalette';
import { setKeybinding } from '../state/keybindings';
import type { RecentWorkflow } from '../state/recentWorkflows';
import type { NodeMetadata, ObjectInfo } from '../types';
import { installTestCommands, type TestCommands, type TestContext } from './helpers/commands';

function catalog(count: number): ObjectInfo {
  const nodes: ObjectInfo = {};
  for (let index = 0; index < count; index += 1) {
    const id = `sample_node_${index}`;
    nodes[id] = { id, display_name: `Sample Node ${index}`, category: 'utility', description: '' } as NodeMetadata;
  }
  return nodes;
}

function search(query: string) {
  fireEvent.change(screen.getByRole('textbox'), { target: { value: query } });
}

function labelOf(option: HTMLElement): string {
  return option.querySelector('.bn-ui-command-label')?.textContent ?? '';
}

function optionNames(): string[] {
  return screen.getAllByRole('option').map(labelOf);
}

function option(label: string): HTMLElement {
  const match = screen.getAllByRole('option').find(candidate => labelOf(candidate) === label);
  if (!match) throw new Error(`no palette option "${label}"`);
  return match;
}

function iconMarkup(name: string): string {
  const { container, unmount } = render(<Icon name={name} size={15} />);
  const markup = container.innerHTML;
  unmount();
  return markup;
}

// The palette's body and the typo matcher load on first use.
beforeAll(async () => { await Promise.all([loadNodeSearches(), loadFuzzyMatcher()]); });

describe('CommandPalette', () => {
  let commands: TestCommands;
  const disposers: Array<() => void> = [];

  function open(context: TestContext = {}) {
    commands = installTestCommands(context);
    render(<CommandPaletteHost />);
    act(() => openCommandPalette());
  }

  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    closeCommandPalette();
    disposers.splice(0).forEach(dispose => dispose());
    commands?.dispose();
  });

  it('renders command palette group headings from locale keys while keeping canonical groups searchable', async () => {
    await setLanguage('es');
    open();

    expect(screen.getByRole('textbox', { name: 'Buscar comandos' })).toHaveAttribute(
      'placeholder',
      'Buscar comandos...',
    );
    expect(screen.getByText('Apariencia')).toHaveClass('bn-ui-command-group');
    expect(screen.queryByText('Appearance')).not.toBeInTheDocument();

    search('Apariencia');
    const localized = optionNames();
    expect(localized.length).toBeGreaterThan(0);
    expect(localized.every(name => name.startsWith('Usar tema '))).toBe(true);

    search('Appearance');
    expect(optionNames()).toEqual(localized);
  });

  it('does no command work while it is closed', () => {
    commands = installTestCommands();
    const when = vi.fn(() => true);
    const provider: PaletteProvider = { id: 'test.rows', groupKey: 'commandPalette.groups.tools', search: vi.fn(() => []) };
    const probe: Command = { id: 'test.probe', titleKey: 'common.close', group: COMMAND_GROUPS.Tools, when, run: () => undefined };

    render(<CommandPaletteHost />);
    disposers.push(registerCommands([probe]), registerPaletteProvider(provider));
    act(() => commands.setContext({ focusMode: true }));
    act(() => setKeybinding('workflow.run', 'Alt+R'));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(when).not.toHaveBeenCalled();
    expect(provider.search).not.toHaveBeenCalled();
    expect(commands.services.nodeCatalog).not.toHaveBeenCalled();
    expect(commands.services.recentWorkflows).not.toHaveBeenCalled();

    act(() => openCommandPalette());

    expect(screen.getByRole('dialog', { name: 'Command palette' })).toBeInTheDocument();
    expect(when).toHaveBeenCalled();
    expect(provider.search).toHaveBeenCalled();
  });

  it('lists commands only until the user types, then at most 20 nodes', () => {
    open({ services: { nodeCatalog: () => catalog(150) } });

    // The Quick Add command ("Add node…") is a command; no node of the catalogue is listed.
    expect(optionNames().some(name => name.startsWith('Add Sample Node'))).toBe(false);
    expect(screen.queryByText('Add Node')).not.toBeInTheDocument();
    expect(optionNames()).toContain('Run workflow');

    search('sample node');

    expect(screen.getByText('Add Node')).toHaveClass('bn-ui-command-group');
    expect(optionNames().filter(name => name.startsWith('Add Sample Node '))).toHaveLength(20);
  });

  it('lists the node named by the query first, ahead of the commands, and Enter adds it', () => {
    const nodes: ObjectInfo = {
      r_biostrings_stats: { id: 'r_biostrings_stats', display_name: 'Biostrings Stats', category: 'sequence', description: 'String statistics' },
      string_operations: { id: 'string_operations', display_name: 'String Operations', category: 'primitive', description: '' },
      string_primitive: { id: 'string_primitive', display_name: 'String', category: 'primitive', description: 'A string value' },
    };
    open({ services: { nodeCatalog: () => nodes } });

    search('string');

    expect(optionNames().slice(0, 3)).toEqual(['Add String', 'Add String Operations', 'Add Biostrings Stats']);
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(commands.services.addNode).toHaveBeenCalledExactlyOnceWith(nodes.string_primitive);
  });

  it('never highlights a greyed-out row: Enter acts on the first row that can act, or on nothing', () => {
    open({ hasSelection: false });
    const active = () => screen.getAllByRole('option').filter(row => row.getAttribute('data-active') === 'true');

    search('run selected nodes');
    expect(option('Run selected nodes')).toBeDisabled();
    expect(active()).toEqual([]);
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(isCommandPaletteOpen()).toBe(true);

    // The first four rows need a selection; the highlight starts on the fifth.
    search('selected');
    const rows = screen.getAllByRole('option');
    expect(rows.slice(0, 4).map(row => (row as HTMLButtonElement).disabled)).toEqual([true, true, true, true]);
    expect(active()).toEqual([option('Fit selection')]);
    fireEvent.mouseMove(option('Run selected nodes'));
    expect(active()).toEqual([option('Fit selection')]);
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'ArrowUp' });
    expect(active()).toEqual([option('Inspector')]);
  });

  it('keeps the commands first when a command title matches as well as any node', () => {
    const nodes: ObjectInfo = {
      settings_node: { id: 'settings_node', display_name: 'Pipeline Settings', category: 'utils', description: '' },
    };
    open({ services: { nodeCatalog: () => nodes } });

    search('settings');

    const names = optionNames();
    expect(names.indexOf('Add Pipeline Settings')).toBeGreaterThan(0);
    expect(names[0]).not.toMatch(/^Add /);
  });

  describe('runs the command a word of whose title the query starts, though a node name starts with it', () => {
    const collisions: ObjectInfo = Object.fromEntries([
      ['minimap2_align', 'Minimap2 Align'],
      ['gridss', 'GRIDSS SV Caller'],
      ['ai_embedding', 'AI Embedding'],
      ['tabix_index', 'Tabix Index'],
      ['select_from_list', 'Select From List'],
      ['workflow_trigger', 'Workflow Trigger'],
      ['csvtk_rename', 'csvtk rename'],
    ].map(([id, display_name]) => [id, { id, display_name, category: 'utils', description: '' } as NodeMetadata]));

    it.each([
      ['minimap', 'Minimap'],
      ['grid', 'Snap to grid'],
      ['ai', 'AI assistant'],
      ['tab', 'New workflow tab'],
      ['select', 'Run selected nodes'],
      ['workflow', 'Run workflow'],
      ['rename', 'Suggest workflow name'],
    ])('"%s"', (query, command) => {
      open({ services: { nodeCatalog: () => collisions } });

      search(query);

      const names = optionNames();
      expect(names[0]).not.toMatch(/^Add /);
      expect(names).toContain(command);
      expect(names.some(name => name.startsWith('Add '))).toBe(true);
      fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
      expect(commands.services.addNode).not.toHaveBeenCalled();
    });

    it('still lists the node first when the query is its whole name', () => {
      open({ services: { nodeCatalog: () => collisions } });

      search('tabix index');

      expect(optionNames()[0]).toBe('Add Tabix Index');
      fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
      expect(commands.services.addNode).toHaveBeenCalledExactlyOnceWith(collisions.tabix_index);
    });
  });

  it('finds every theme palette by the word "theme"', async () => {
    const { listPalettes } = await import('../state/palettes');
    open();

    search('theme');

    const names = optionNames();
    expect(names.length).toBeGreaterThanOrEqual(listPalettes().length);
    expect(names.filter(name => /^Use .+ theme$/.test(name))).toHaveLength(listPalettes().length);
  });

  it('finds a panel by the name it had before', async () => {
    await setLanguage('en');
    open();
    for (const [old, title] of [['node library', 'Open nodes'], ['environments', 'Open environment'], ['workspace', 'Open files']]) {
      search(old);
      expect(optionNames()).toContain(title);
    }
  });

  it('finds a panel by the Spanish name it had before', async () => {
    await setLanguage('es');
    try {
      open();
      for (const [old, title] of [['biblioteca de nodos', 'Abrir nodos'], ['entornos', 'Abrir entorno'], ['artefactos runtime', 'Abrir artefactos de ejecución']]) {
        search(old);
        expect(optionNames()).toContain(title);
      }
    } finally {
      await setLanguage('en');
    }
  });

  it('gives a row a title line and a description line, and says when nothing matches', () => {
    const nodes: ObjectInfo = {
      string_primitive: { id: 'string_primitive', display_name: 'String', category: 'primitive', description: 'A string value' },
    };
    open({ services: { nodeCatalog: () => nodes } });

    search('string');
    const label = option('Add String').querySelector('.bn-ui-command-label');
    expect(label).toHaveTextContent(/^Add String$/);
    expect(label?.nextElementSibling).toHaveClass('bn-ui-command-description');
    expect(label?.nextElementSibling).toHaveTextContent(/^A string value$/);

    search('zzzz-nothing');
    expect(screen.getByText('No commands or nodes match')).toBeInTheDocument();
  });

  it('adds the chosen node and closes', () => {
    const nodes = catalog(150);
    open({ services: { nodeCatalog: () => nodes } });

    search('Sample Node 42');
    fireEvent.click(option('Add Sample Node 42'));

    expect(commands.services.addNode).toHaveBeenCalledExactlyOnceWith(nodes.sample_node_42);
    expect(isCommandPaletteOpen()).toBe(false);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  describe('finds a node by the label its row shows', () => {
    const nodes: ObjectInfo = {
      fastqc: { id: 'fastqc', display_name: 'FastQC', category: 'qc', description: 'Read quality report' },
      picard_add_read_groups: { id: 'picard_add_read_groups', display_name: 'Add Read Groups', category: 'alignment', description: '' },
      sleep: { id: 'sleep', display_name: 'Sleep', category: 'utility', description: 'Wait' },
    } as ObjectInfo;

    it.each(['add sleep', 'Add Sleep', 'add  sleep'])('"%s" lists Add Sleep first', query => {
      open({ services: { nodeCatalog: () => nodes } });

      search(query);

      expect(optionNames()[0]).toBe('Add Sleep');
      fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
      expect(commands.services.addNode).toHaveBeenCalledExactlyOnceWith(nodes.sleep);
    });

    it('still finds a node whose own name starts with the verb', () => {
      open({ services: { nodeCatalog: () => nodes } });

      search('add read groups');

      expect(optionNames()[0]).toBe('Add Add Read Groups');
    });

    it('lists nodes for the verb alone and for the group name', () => {
      open({ services: { nodeCatalog: () => nodes } });

      search('add');
      expect(optionNames()).toEqual(expect.arrayContaining(['Add FastQC', 'Add Sleep', 'Add Add Read Groups']));

      search('add node');
      expect(optionNames()).toEqual(expect.arrayContaining(['Add FastQC', 'Add Sleep']));
    });

    it('uses the Spanish label in Spanish', async () => {
      await setLanguage('es');
      try {
        open({ services: { nodeCatalog: () => nodes } });

        search('añadir fastqc');
        expect(optionNames()[0]).toBe('Añadir FastQC');

        search('Añadir Sleep');
        expect(optionNames()[0]).toBe('Añadir Sleep');
      } finally {
        await setLanguage('en');
      }
    });
  });

  it('finds a node by a search alias', () => {
    const nodes = catalog(60);
    nodes.llm_prompt = {
      id: 'llm_prompt', display_name: 'LLM Prompt', category: 'ai', description: 'Run a prompt.',
      search_aliases: ['language model'],
    } as NodeMetadata;
    open({ services: { nodeCatalog: () => nodes } });

    search('language model');

    expect(optionNames()).toContain('Add LLM Prompt');
  });

  it('shows the binding in effect next to a command', () => {
    open();
    const shortcut = () => option('Run workflow').querySelector('.bn-ui-kbd-list');

    expect(shortcut()).toHaveAccessibleName('Ctrl+Enter');

    act(() => setKeybinding('workflow.run', 'Alt+Shift+R'));
    expect(shortcut()).toHaveAccessibleName('Alt+Shift+R');

    act(() => setKeybinding('workflow.run', ''));
    expect(shortcut()).toBeNull();
  });

  it('runs the selected command and closes', () => {
    open();

    search('toggle console');
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });

    expect(commands.services.toggleConsole).toHaveBeenCalledOnce();
    expect(commands.services.toggleRunsDrawer).not.toHaveBeenCalled();
    expect(isCommandPaletteOpen()).toBe(false);
  });

  it('keeps the console and the runs drawer apart', () => {
    open();

    search('runs drawer');
    expect(optionNames()).toEqual(['History']);
    fireEvent.click(option('History'));

    expect(commands.services.toggleRunsDrawer).toHaveBeenCalledOnce();
    expect(commands.services.toggleConsole).not.toHaveBeenCalled();
  });

  it('matches a command by its keywords and marks a checked one', () => {
    const check = iconMarkup('check');
    open();
    const icon = () => option('Focus mode').querySelector('[aria-hidden="true"]')?.innerHTML;

    search('exit focus mode');
    expect(optionNames()).toEqual(['Focus mode']);
    expect(icon()).not.toBe(check);

    act(() => commands.setContext({ focusMode: true }));
    expect(icon()).toBe(check);
  });

  it('leaves commands that are not palette entries out', () => {
    open();

    expect(optionNames()).not.toContain('Open command palette');
    expect(optionNames()).not.toContain('Exit subgraph');
    expect(optionNames()).not.toContain('Redo alternate');
  });

  it('has no host-only command in the cloud editor', () => {
    open();
    const hostOnly = [
      'Run selected nodes',
      'Open environment',
      'Open runtime artifacts',
      'Execution cache',
      'Clear execution cache',
      'Clear pending queue',
    ];
    expect(optionNames()).toEqual(expect.arrayContaining(hostOnly));

    act(() => commands.setContext({ editorMode: true }));

    const names = optionNames();
    for (const title of hostOnly) expect(names).not.toContain(title);
    expect(names).toContain('Run workflow');
  });

  it('lists recent workflows with the workflow commands and opens the chosen one', () => {
    const recent: RecentWorkflow[] = [
      { id: 'r1', name: 'Variant calling', source: 'template', openedAt: 2, filename: 'variant_calling.json' },
      { id: 'r2', name: 'RNA-seq', source: 'template', openedAt: 1, filename: 'rnaseq.json' },
    ];
    open({ services: { recentWorkflows: () => recent } });

    const group = option('Open recent: Variant calling').parentElement!;
    expect(group.querySelector('.bn-ui-command-group')).toHaveTextContent('Workflow');
    expect(group).toContainElement(option('Run workflow'));

    search('rnaseq.json');
    expect(optionNames()).toEqual(['Open recent: RNA-seq']);
    fireEvent.click(screen.getByRole('option'));

    expect(commands.services.openRecentWorkflow).toHaveBeenCalledExactlyOnceWith(recent[1]);
  });
});

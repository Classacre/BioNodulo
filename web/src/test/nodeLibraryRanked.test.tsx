import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NodeMetadata, ObjectInfo } from '../types';
import { apiGet } from '../api/client';
import { toggleNodeBookmark } from '../state/nodeBookmarks';
import { getDefaultStore } from 'jotai';
import { activeModalAtom, closeModal } from '../features/modals/modalRegistry';

vi.mock('../api/client', () => ({
  apiGet: vi.fn(() => Promise.resolve({ schema_version: 1, total: 34248 })),
}));

function node(id: string, display_name: string, category: string, description = ''): NodeMetadata {
  return { id, display_name, category, description };
}

const catalogue: ObjectInfo = {
  r_biostrings_stats: node('r_biostrings_stats', 'Biostrings Stats', 'sequence', 'String statistics'),
  string_operations: node('string_operations', 'String Operations', 'primitive', 'Upper-case, concatenate'),
  string_primitive: node('string_primitive', 'String', 'primitive', 'A string value'),
  debug: node('debug', 'Debug', 'utils/dev', 'Print any value'),
  reader: node('reader', 'Reader', 'input', 'Reads a file'),
  aligner: node('aligner', 'Aligner', 'alignment', 'Aligns reads'),
  custom: node('custom', 'Custom Thing', 'custom_tools', 'Made here'),
};

async function renderPanel(objectInfo: ObjectInfo = catalogue) {
  const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
  const onAddNode = vi.fn();
  const view = render(
    <NodeLibraryPanel objectInfo={objectInfo} onAddNode={onAddNode} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />,
  );
  const search = screen.getByRole('combobox', { name: 'Search nodes' });
  return { ...view, onAddNode, search };
}

const optionNames = () => screen.queryAllByRole('option').map(option => option.querySelector('.node-search-result-title')?.textContent);

describe('Nodes panel ranking', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('adds the top hit for the typed query on Enter', async () => {
    const { onAddNode, search } = await renderPanel();

    await userEvent.type(search, 'string{Enter}');

    expect(onAddNode).toHaveBeenCalledExactlyOnceWith(catalogue.string_primitive);
  });

  it('shows one ranked list without category headers while searching, with the matched letters marked', async () => {
    const { search } = await renderPanel();
    expect(document.querySelectorAll('.node-category-toggle').length).toBeGreaterThan(0);

    await userEvent.type(search, 'string');

    expect(document.querySelectorAll('.node-category-toggle')).toHaveLength(0);
    expect(optionNames()).toEqual(['String', 'String Operations', 'Biostrings Stats']);
    const first = screen.getAllByRole('option')[0];
    expect(first).toHaveAccessibleName('String');
    expect(first.querySelector('mark')).toHaveTextContent('String');
    expect(within(first).getByText('Primitives')).toHaveClass('node-search-result-category');
    expect(screen.getByText('3 matches')).toBeInTheDocument();
  });

  it('moves the active row with the arrow keys and adds it on Enter', async () => {
    const { onAddNode, search } = await renderPanel();
    await userEvent.type(search, 'string');
    const options = screen.getAllByRole('option');
    expect(search).toHaveAttribute('aria-activedescendant', options[0].id);
    expect(options[0]).toHaveAttribute('aria-selected', 'true');

    await userEvent.keyboard('{ArrowDown}');
    expect(search).toHaveAttribute('aria-activedescendant', options[1].id);
    await userEvent.keyboard('{ArrowUp}{ArrowUp}');
    expect(search).toHaveAttribute('aria-activedescendant', options[2].id);
    await userEvent.keyboard('{Enter}');

    expect(onAddNode).toHaveBeenCalledExactlyOnceWith(catalogue.r_biostrings_stats);
  });

  it('starts a new query at its first row', async () => {
    const { onAddNode, search } = await renderPanel();
    await userEvent.type(search, 'string{ArrowDown}');
    await userEvent.clear(search);
    await userEvent.type(search, 'debug{Enter}');

    expect(onAddNode).toHaveBeenCalledExactlyOnceWith(catalogue.debug);
  });

  it('keeps every control out of the options: the star favourites by mouse, a click on the row adds', async () => {
    const { onAddNode, search } = await renderPanel();
    await userEvent.type(search, 'debug');
    const option = screen.getByRole('option', { name: 'Debug' });

    expect(within(option).queryAllByRole('button')).toHaveLength(0);
    expect(option.querySelectorAll('button, a[href], input, select, textarea, [tabindex]')).toHaveLength(0);

    fireEvent.click(within(option).getByTitle('Add Debug to favourites (Ctrl+D)'));
    expect(onAddNode).not.toHaveBeenCalled();
    expect(option).toHaveAccessibleDescription('Print any value Favourite');
    expect(within(option).getByTitle('Remove Debug from favourites (Ctrl+D)')).toHaveClass('is-on');

    fireEvent.click(option.querySelector('.node-search-result-action')!);
    expect(onAddNode).toHaveBeenCalledExactlyOnceWith(catalogue.debug);
    expect(search).toHaveFocus();
  });

  it('favourites the active row with Ctrl+D from the search box', async () => {
    const { onAddNode, search } = await renderPanel();
    await userEvent.type(search, 'string{ArrowDown}');
    expect(search).toHaveAccessibleDescription(/Enter adds it, Ctrl\+D adds it to favourites or removes it/);

    await userEvent.keyboard('{Control>}d{/Control}');
    expect(screen.getByRole('option', { name: 'String Operations' })).toHaveAccessibleDescription(/Favourite$/);
    expect(screen.getByRole('option', { name: 'String' })).not.toHaveAccessibleDescription(/Favourite$/);
    await userEvent.keyboard('{Control>}d{/Control}');
    expect(screen.getByRole('option', { name: 'String Operations' })).not.toHaveAccessibleDescription(/Favourite$/);
    expect(onAddNode).not.toHaveBeenCalled();
  });

  it('has a listbox of options only, each with its place among the node rows', async () => {
    const { search } = await renderPanel();
    const listbox = screen.getByRole('listbox', { name: 'Nodes' });
    expect(search).toHaveAttribute('aria-controls', listbox.id);

    // Browsing: category headers are buttons beside the listbox, not in it.
    expect(within(listbox).queryAllByRole('button')).toHaveLength(0);
    expect(screen.getAllByRole('button', { name: /^Input\s*1$/ })[0].closest('[role="listbox"]')).toBeNull();
    const browsing = within(listbox).getAllByRole('option');
    expect(browsing.map(option => option.getAttribute('aria-posinset'))).toEqual(browsing.map((_, index) => String(index + 1)));
    expect(new Set(browsing.map(option => option.getAttribute('aria-setsize')))).toEqual(new Set([String(browsing.length)]));

    await userEvent.type(search, 'string');
    const roles = [...listbox.querySelectorAll('[role]')].map(element => element.getAttribute('role'));
    expect(new Set(roles)).toEqual(new Set(['option']));
    const options = within(listbox).getAllByRole('option');
    expect(options.map(option => [option.getAttribute('aria-posinset'), option.getAttribute('aria-setsize')]))
      .toEqual([['1', '3'], ['2', '3'], ['3', '3']]);
  });

  it('caps a long result list and shows the rest on request', async () => {
    const many: ObjectInfo = {};
    for (let index = 0; index < 150; index += 1) {
      many[`sample_${index}`] = node(`sample_${index}`, `Sample ${index}`, 'utils');
    }
    const { search } = await renderPanel(many);
    await userEvent.type(search, 'sample');

    expect(screen.getByText('150 matches')).toBeInTheDocument();
    const list = document.querySelector('.node-library-results') as HTMLElement;
    // Windowed: scroll to the end to bring the last rows into the DOM.
    fireEvent.scroll(list, { target: { scrollTop: 100_000 } });
    fireEvent.click(screen.getByRole('button', { name: 'Show all 150 matches' }));
    expect(screen.queryByRole('button', { name: 'Show all 150 matches' })).not.toBeInTheDocument();
  });
});

describe('Nodes panel while browsing', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    localStorage.clear();
    vi.mocked(apiGet).mockClear();
  });

  it('puts the search box first and offers All, Favourites and Recent', async () => {
    const { container, search } = await renderPanel();
    const body = container.querySelector('.rail-panel-body')!;

    expect(body.firstElementChild).toContainElement(search);
    const tabs = screen.getAllByRole('tab');
    expect(tabs.map(tab => tab.textContent)).toEqual(['All', 'Favourites', 'Recent']);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('7 nodes available').closest('.node-library-footer')).not.toBeNull();
    expect(screen.queryByText(/reference definitions/)).not.toBeInTheDocument();
  });

  it('names a category the table does not know readably', async () => {
    await renderPanel();
    expect(screen.getByRole('button', { name: /^Custom tools\s*1$/ })).toBeInTheDocument();
  });

  it('lets Enter and the arrow keys reach only rows that are shown', async () => {
    const { onAddNode, search } = await renderPanel({ reader: catalogue.reader, aligner: catalogue.aligner });
    search.focus();
    // Input is open by default; Alignment is collapsed, so Aligner is not reachable.
    await userEvent.keyboard('{ArrowDown}{Enter}');
    expect(onAddNode).toHaveBeenCalledExactlyOnceWith(catalogue.reader);
  });

  it('lists favourites and recently added nodes with their use count', async () => {
    const { onAddNode, search } = await renderPanel();
    act(() => toggleNodeBookmark('aligner'));

    fireEvent.click(screen.getByRole('tab', { name: 'Favourites' }));
    expect(optionNames()).toEqual(['Aligner']);

    await userEvent.type(search, 'debug{Enter}');
    await userEvent.clear(search);
    await userEvent.type(search, 'debug{Enter}');
    await userEvent.clear(search);
    await userEvent.type(search, 'reader{Enter}');
    await userEvent.clear(search);
    expect(onAddNode).toHaveBeenCalledTimes(3);

    fireEvent.click(screen.getByRole('tab', { name: 'Recent' }));
    expect(optionNames()).toEqual(['Reader', 'Debug']);
    expect(screen.getByRole('option', { name: 'Debug' }).querySelector('.node-usage-badge')).toHaveTextContent('2×');

    fireEvent.click(screen.getByRole('button', { name: 'Clear recent' }));
    expect(screen.getByText('Nodes you add show up here.')).toBeInTheDocument();
  });

  it('opens Tool Atlas and the bio.tools registry from the Browse more menu', async () => {
    await renderPanel();
    const browse = screen.getByRole('button', { name: 'Browse more' });
    expect(apiGet).not.toHaveBeenCalled();

    fireEvent.click(browse);
    expect(browse).toHaveAttribute('aria-expanded', 'true');
    const items = await screen.findAllByRole('menuitem');
    expect(items.map(item => item.textContent)).toEqual(['Tool Atlas', expect.stringMatching(/^bio\.tools registry/)]);
    expect(await screen.findByRole('menuitem', { name: 'bio.tools registry · 34,248 reference definitions' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Tool Atlas' }));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    // The Atlas opens through the modal registry, with the panel's way of
    // adding a node.
    const open = getDefaultStore().get(activeModalAtom);
    expect(open?.id).toBe('toolAtlas');
    const args = open?.args as { onAddNode: (meta: NodeMetadata) => void };
    expect(typeof args.onAddNode).toBe('function');
    act(() => closeModal('toolAtlas'));
  });

  it('adds from an open Tool Atlas through the handler of the latest render', async () => {
    const { onAddNode, rerender } = await renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Browse more' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Tool Atlas' }));
    const args = getDefaultStore().get(activeModalAtom)?.args as { onAddNode: (meta: NodeMetadata) => void };

    // The workflow changes while the Atlas is open: the shell hands the panel
    // a handler that adds to the new workflow.
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const latest = vi.fn();
    rerender(<NodeLibraryPanel objectInfo={catalogue} onAddNode={latest} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);

    act(() => args.onAddNode(catalogue.aligner));
    expect(latest).toHaveBeenCalledExactlyOnceWith(catalogue.aligner);
    expect(onAddNode).not.toHaveBeenCalled();
    act(() => closeModal('toolAtlas'));
  });
});

describe('typing while the Nodes panel opens', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('hands keystrokes typed before the panel exists to its search box', async () => {
    const { captureNodeSearchTyping } = await import('../features/nodeSearch/typeahead');
    const elsewhere = vi.fn();
    window.addEventListener('keydown', elsewhere);
    try {
      captureNodeSearchTyping();
      for (const key of ['s', 't', 'x', 'Backspace', 'r']) fireEvent.keyDown(window, { key });
      expect(elsewhere).not.toHaveBeenCalled();

      const { onAddNode, search } = await renderPanel();
      expect(search).toHaveValue('str');
      expect(search).toHaveFocus();
      await userEvent.keyboard('ing{Enter}');
      expect(search).toHaveValue('string');
      expect(onAddNode).toHaveBeenCalledExactlyOnceWith(catalogue.string_primitive);

      // While the panel is open, opening it again captures nothing.
      elsewhere.mockClear();
      captureNodeSearchTyping();
      fireEvent.keyDown(window, { key: 'q' });
      expect(elsewhere).toHaveBeenCalledOnce();
    } finally {
      window.removeEventListener('keydown', elsewhere);
    }
  });

  it('stops capturing after its time limit but keeps what was typed for a panel that opens late', async () => {
    const { captureNodeSearchTyping } = await import('../features/nodeSearch/typeahead');
    const elsewhere = vi.fn();
    window.addEventListener('keydown', elsewhere);
    vi.useFakeTimers();
    try {
      captureNodeSearchTyping();
      for (const key of ['f', 'a', 's']) fireEvent.keyDown(window, { key });
      expect(elsewhere).not.toHaveBeenCalled();
      vi.advanceTimersByTime(4100);
      fireEvent.keyDown(window, { key: 'x' });
      expect(elsewhere).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
      window.removeEventListener('keydown', elsewhere);
    }

    const { search } = await renderPanel();
    expect(search).toHaveValue('fas');
  });

  it('leaves a key aimed at a text field to that field', async () => {
    const { captureNodeSearchTyping, takeNodeSearchTyping } = await import('../features/nodeSearch/typeahead');
    const field = document.createElement('input');
    document.body.append(field);
    const typedIntoField = vi.fn();
    field.addEventListener('keydown', typedIntoField);
    try {
      captureNodeSearchTyping();
      fireEvent.keyDown(field, { key: 'a' });
      fireEvent.keyDown(window, { key: 'b' });
      expect(typedIntoField).toHaveBeenCalledOnce();
      expect(takeNodeSearchTyping()).toBe('b');
    } finally {
      field.remove();
    }
  });
});

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { getDefaultStore } from 'jotai';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo } from '../types';
import { nodeSearchFocusAtom } from '../state/uiAtoms';

vi.mock('../api/client', () => ({
  apiGet: vi.fn(() => new Promise(() => undefined)),
}));

const objectInfo: ObjectInfo = {
  string_primitive: {
    id: 'string_primitive', display_name: 'String', category: 'Primitives', description: 'A text value',
    input_types: { required: {} }, return_types: ['STRING'], return_names: ['value'],
  },
  fastqc: {
    id: 'fastqc', display_name: 'FastQC', category: 'Quality Control', description: 'Read quality report',
    input_types: { required: { reads: { type: 'FASTQ' } } }, return_types: ['HTML'], return_names: ['report'],
  },
};

async function renderPanel() {
  const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
  render(
    <div>
      <button type="button">elsewhere</button>
      <NodeLibraryPanel objectInfo={objectInfo} onAddNode={vi.fn()} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />
    </div>,
  );
  return screen.getByRole('combobox', { name: 'Search nodes' });
}

describe('Node search focus', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('takes typing straight away when the panel opens', async () => {
    const search = await renderPanel();

    expect(search).toHaveFocus();
    await userEvent.keyboard('fastq');

    expect(search).toHaveValue('fastq');
    expect(screen.getByRole('option', { name: 'FastQC' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'String' })).not.toBeInTheDocument();
  });

  it('refocuses and selects the query when node search is requested while open', async () => {
    const search = await renderPanel();
    await userEvent.keyboard('fastq');
    screen.getByRole('button', { name: 'elsewhere' }).focus();
    expect(search).not.toHaveFocus();

    act(() => getDefaultStore().set(nodeSearchFocusAtom, request => request + 1));

    expect(search).toHaveFocus();
    await userEvent.keyboard('string');
    expect(search).toHaveValue('string');
  });

  it('leaves the caret in Quick Add or a dialog that took it while the panel was loading', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const view = render(<div data-overlay="true"><input aria-label="Quick add" /></div>);
    const quickAdd = screen.getByRole('textbox', { name: 'Quick add' });
    quickAdd.focus();

    // The panel's code arrives now.
    view.rerender(
      <>
        <div data-overlay="true"><input aria-label="Quick add" /></div>
        <NodeLibraryPanel objectInfo={objectInfo} onAddNode={vi.fn()} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />
      </>,
    );
    expect(screen.getByRole('combobox', { name: 'Search nodes' })).toBeInTheDocument();
    expect(quickAdd).toHaveFocus();
  });
});

describe('Recent nodes', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    Element.prototype.scrollIntoView = vi.fn();
    localStorage.clear();
  });

  it('remembers a node added from a panel that closes as it adds ("Close library after add")', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    function Library() {
      const [open, setOpen] = useState(true);
      return open
        // The panel is gone in the same update in which the node is added.
        ? <NodeLibraryPanel objectInfo={objectInfo} onAddNode={() => setOpen(false)} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />
        : <button type="button" onClick={() => setOpen(true)}>Open library</button>;
    }
    render(<Library />);
    await userEvent.keyboard('fastq');
    fireEvent.click(screen.getByRole('option', { name: 'FastQC' }));
    expect(screen.queryByRole('combobox', { name: 'Search nodes' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Open library' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Recent' }));
    expect(within(screen.getByRole('listbox', { name: 'Nodes' })).getByRole('option', { name: 'FastQC' })).toBeInTheDocument();
    expect(within(screen.getByRole('listbox', { name: 'Nodes' })).queryByRole('option', { name: 'String' })).not.toBeInTheDocument();
  });
});

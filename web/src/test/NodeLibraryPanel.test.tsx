import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { loadFuzzyMatcher } from '../features/nodeSearch/fuzzyMatcher';
import type { ObjectInfo } from '../types';

const objectInfo: ObjectInfo = {
  fastqc: {
    id: 'fastqc',
    display_name: 'FastQC',
    category: 'Quality Control',
    description: 'Read quality report',
    input_types: { required: { reads: { type: 'FASTQ' } } },
    return_types: ['HTML'],
    return_names: ['report'],
    requires_external_tools: ['fastqc'],
  },
  multiqc: {
    id: 'multiqc',
    display_name: 'MultiQC',
    category: 'Quality Control',
    description: 'Aggregate reports',
    input_types: { required: { reports: { type: 'FILE' } } },
    return_types: ['HTML'],
    return_names: ['report'],
    requires_external_tools: ['multiqc'],
  },
};

const objectInfoWithFallbackCategory: ObjectInfo = {
  mystery: {
    id: 'mystery',
    display_name: 'Mystery Tool',
    category: '',
    description: 'No category metadata',
    input_types: { required: { input: { type: 'FILE' } } },
    return_types: ['FILE'],
  },
};

// The typo matcher loads on first use.
beforeAll(() => loadFuzzyMatcher());

describe('NodeLibraryPanel i18n', () => {
  let originalLocalStorage: Storage;

  beforeEach(() => {
    originalLocalStorage = window.localStorage;
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: originalLocalStorage,
    });
  });

  it('shows a persistent registry failure and an actionable Retry without an endless skeleton', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const retry = vi.fn();
    render(<NodeLibraryPanel objectInfo={{}} loading={false} error="Registry timed out"
      onRetry={retry} onAddNode={vi.fn()} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Registry timed out');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(retry).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Loading Nodes...')).not.toBeInTheDocument();
  });

  it('renders panel controls and result affordances from the active locale', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <NodeLibraryPanel
        objectInfo={objectInfo}
        onAddNode={() => undefined}
        onClose={() => undefined}
      />,
    );

    expect(screen.getByText('Nodos')).toBeInTheDocument();
    expect(screen.getByTitle('Cerrar nodos')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Buscar nodos...')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Buscar nodos' })).toBeInTheDocument();
    expect(screen.getByText('2 nodos disponibles')).toBeInTheDocument();
    expect(screen.getAllByText('Control de calidad').length).toBeGreaterThan(0);
    expect(screen.queryByText('Quality Control')).not.toBeInTheDocument();
    expect(screen.getByTitle('Añadir FastQC')).toBeInTheDocument();
    expect(screen.getByTitle('Añadir FastQC a favoritos (Ctrl+D)')).toBeInTheDocument();

    fireEvent.change(screen.getByRole('combobox', { name: 'Buscar nodos' }), {
      target: { value: 'Quality Control' },
    });

    expect(screen.getByText('2 coincidencias')).toBeInTheDocument();
    expect(screen.getAllByText('Control de calidad').length).toBeGreaterThan(0);

    fireEvent.change(screen.getByRole('combobox', { name: 'Buscar nodos' }), {
      target: { value: 'zz' },
    });

    expect(screen.getByText('0 coincidencias')).toBeInTheDocument();
    expect(screen.getByText('Ningún nodo coincide con "zz"')).toBeInTheDocument();
  });

  it('localizes the fallback category label for uncategorized nodes', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <NodeLibraryPanel
        objectInfo={objectInfoWithFallbackCategory}
        onAddNode={() => undefined}
        onClose={() => undefined}
      />,
    );

    expect(screen.getAllByText('Otro').length).toBeGreaterThan(0);
    expect(screen.queryByText('Other')).not.toBeInTheDocument();
  });

  it('mounts a screenful of rows and reads bookmarks once for a large catalogue', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const large: ObjectInfo = {};
    for (let index = 0; index < 2_000; index += 1) {
      const id = `reader_${String(index).padStart(4, '0')}`;
      large[id] = { id, display_name: `Reader ${index}`, category: 'input', description: 'Reads a file' };
    }
    const getItem = vi.spyOn(Storage.prototype, 'getItem');
    try {
      render(<NodeLibraryPanel objectInfo={large} onAddNode={vi.fn()} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);

      // The input group opens by default, so all 2000 nodes are listed.
      expect(screen.getByRole('button', { name: /Input\s*2000/ })).toBeInTheDocument();
      const mountedRows = document.querySelectorAll('.node-library-result').length;
      expect(mountedRows).toBeGreaterThan(5);
      expect(mountedRows).toBeLessThan(40);
      expect(getItem.mock.calls.filter(([key]) => key === 'bionodulo.nodeBookmarks').length).toBeLessThanOrEqual(1);
    } finally {
      getItem.mockRestore();
    }
  });

  it('tells assistive technology where a mounted row sits in the whole list and keeps the active row in the DOM', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const large: ObjectInfo = {};
    for (let index = 0; index < 300; index += 1) {
      const id = `reader_${String(index).padStart(4, '0')}`;
      large[id] = { id, display_name: `Reader ${index}`, category: 'input', description: 'Reads a file' };
    }
    render(<NodeLibraryPanel objectInfo={large} onAddNode={vi.fn()} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);
    const search = screen.getByRole('combobox', { name: 'Search nodes' });
    const activeRow = () => document.getElementById(search.getAttribute('aria-activedescendant') ?? '');

    const options = screen.getAllByRole('option');
    expect(options.length).toBeLessThan(40);
    const last = options[options.length - 1];
    expect(last).toHaveAttribute('aria-setsize', '300');
    expect(last).toHaveAttribute('aria-posinset', String(options.length));
    expect(activeRow()).toHaveAccessibleName('Reader 0');

    // A wheel scroll moves the window far from the active row.
    fireEvent.scroll(document.querySelector('.node-library-results')!, { target: { scrollTop: 10_000 } });
    expect(activeRow()).toHaveAccessibleName('Reader 0');
    expect(activeRow()).toHaveAttribute('aria-posinset', '1');
    expect(screen.getAllByRole('option').some(option => option.getAttribute('aria-posinset') === '200')).toBe(true);
  });

  it('groups older spellings of a category with its id, in table order', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const mixed: ObjectInfo = {
      ...objectInfo,
      trim: { id: 'trim', display_name: 'Trim', category: 'trimming' },
      qc_new: { id: 'qc_new', display_name: 'Coverage QC', category: 'qc' },
      reader: { id: 'reader', display_name: 'Reader', category: 'input' },
    };

    render(<NodeLibraryPanel objectInfo={mixed} onAddNode={vi.fn()} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);

    const headers = [...document.querySelectorAll('.node-category-toggle')].map(header => header.textContent);
    expect(headers).toEqual(['Input1', 'Quality Control3', 'Read Preprocessing1']);
    expect(screen.getByTitle('Add Coverage QC')).toBeInTheDocument();
    expect(screen.getByTitle('Add FastQC')).toBeInTheDocument();
  });

  it('adds the typed query\'s node when Enter arrives before the list caught up', async () => {
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const onAddNode = vi.fn();
    render(<NodeLibraryPanel objectInfo={objectInfo} onAddNode={onAddNode} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);
    const input = screen.getByRole('combobox', { name: 'Search nodes' }) as HTMLInputElement;
    const actEnvironment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
    const wasActEnvironment = actEnvironment.IS_REACT_ACT_ENVIRONMENT;
    // Outside act, React commits the keystroke at once and renders the
    // deferred list later, the way a browser does while a user types fast.
    actEnvironment.IS_REACT_ACT_ENVIRONMENT = false;
    try {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'multi');
      input.dispatchEvent(new Event('input', { bubbles: true }));
      expect(input.value).toBe('multi');
      // The list still shows the previous query (FastQC first), and says so.
      expect(screen.getByText('2 nodes available')).toBeInTheDocument();
      expect(document.querySelector('.node-library-results')).toHaveAttribute('aria-busy', 'true');
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    } finally {
      actEnvironment.IS_REACT_ACT_ENVIRONMENT = wasActEnvironment;
    }

    expect(onAddNode).toHaveBeenCalledTimes(1);
    expect(onAddNode.mock.calls[0][0].id).toBe('multiqc');
    expect(document.querySelector('.node-library-results')).toHaveAttribute('aria-busy', 'false');
  });
});

import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { setLanguage } from '../i18n';
import InspectorParams, { inspectorRows, rowMatches, type ParamLink } from '../features/inspector/InspectorParams';
import { inspectorSectionsAtom } from '../features/inspector/inspectorState';
import { checkGraph } from '../features/issues/graphChecks';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { NodeMetadata } from '../types';
import { defaultsFor } from '../utils';

const NO_LINKS: ReadonlyMap<string, ParamLink> = new Map();

const tool: NodeMetadata = {
  id: 'tool', display_name: 'Trim reads', category: 'trimming',
  input_types: {
    required: {
      reads: { type: 'FASTQ' },
      adapter: { type: 'STRING', default: 'AGATCGGAAGAGC', description: 'Adapter sequence to cut from the 3\' end' },
    },
    optional: {
      min_length: { type: 'INT', default: 20, min: 0, max: 500, label: 'Shortest read kept', description: 'Reads shorter than this are dropped' },
      mode: { type: 'STRING', default: 'fast', options: ['fast', 'careful'] },
      threads: { type: 'INT', default: 4, advanced: true, description: 'CPU threads' },
      careful_rounds: { type: 'INT', default: 2, advanced: true, displayOptions: { show: { mode: ['careful'] } } },
      quality: { type: 'INT', default: 20 },
    },
  },
};

interface Options {
  meta?: NodeMetadata;
  params?: Record<string, unknown>;
  links?: ReadonlyMap<string, ParamLink>;
  kept?: string[];
}

function view({ meta = tool, params = {}, links = NO_LINKS, kept = [] }: Options = {}) {
  const onParam = vi.fn();
  const onShowOnNode = vi.fn();
  const element = (next: Record<string, unknown>) => (
    <InspectorParams meta={meta} params={next} links={links} kept={kept} onParam={onParam} onShowOnNode={onShowOnNode} />
  );
  const result = render(element(params));
  return { onParam, onShowOnNode, rerender: (next: Record<string, unknown>) => result.rerender(element(next)) };
}

const row = (key: string) => document.querySelector<HTMLElement>(`[data-param="${key}"]`)!;
const keys = () => Array.from(document.querySelectorAll<HTMLElement>('[data-param]')).map(element => element.dataset.param);

beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(inspectorSectionsAtom, { required: true, optional: true, advanced: false });
});
afterEach(cleanup);

describe('what the step calls its choices', () => {
  const labels = { 1: 'Streptococcus pyogenes', 5: 'Escherichia coli' };
  const typing: NodeMetadata = {
    id: 'typing', display_name: 'Typing', category: 'typing',
    input_types: {
      required: { species: { type: 'STRING', default: '5', options: ['1', '5'], option_labels: labels } },
      optional: { strain: { type: 'STRING', displayOptions: { show: { species: ['1'] } } } },
    },
  };

  it('stands in the default, and in the condition of a parameter that depends on the choice', () => {
    view({ meta: typing });
    expect(row('species')).toHaveTextContent('Default: Escherichia coli (5)');
    expect(row('strain')).toHaveTextContent('Streptococcus pyogenes (1)');
  });

  it('is there for the species of chewBBACA, which start open and are named by the check', () => {
    const catalogue = normalizeObjectInfo(rawMetadata);
    const meta = catalogue.chewbbaca_downloadschema;
    const params = defaultsFor(meta);
    expect(params).toEqual({ schema_id: 1 });
    view({ meta, params });
    const field = screen.getByLabelText<HTMLSelectElement>('Species ID');
    expect(field).toHaveDisplayValue('Choose a value');
    expect(field.options).toHaveLength(17);
    expect(field.options[5]).toHaveTextContent('Escherichia coli (5)');
    const nodes = [{ id: 'n', type: meta.id, position: [0, 0] as [number, number], params }];
    expect(checkGraph({ nodes, edges: [] }, catalogue).map(({ input }) => input)).toEqual(['species_id']);
  });

  it('no step of the catalogue starts at a choice nobody made', () => {
    const catalogue = normalizeObjectInfo(rawMetadata);
    const open = Object.entries(catalogue).flatMap(([id, meta]) => Object.entries(meta.input_types?.required ?? {})
      .filter(([, spec]) => spec.options?.length && spec.default === undefined).map(([key]) => [id, key] as const));
    expect(open.length).toBeGreaterThan(0);
    for (const [id, key] of open) expect(defaultsFor(catalogue[id])).not.toHaveProperty(key);
  });
});

describe('the Parameters tab', () => {
  it('lists the parameters in Required, Optional and Advanced, with counts; Advanced opens on demand', () => {
    view();
    const heads = screen.getAllByRole('heading', { level: 3 }).map(head => head.textContent);
    expect(heads).toEqual(['Required1', 'Optional3', 'Advanced2']);
    // The FASTQ input is a port, listed on the Info tab, not a parameter.
    expect(keys()).toEqual(['adapter', 'min_length', 'mode', 'quality']);
    const advanced = screen.getByRole('button', { name: /Advanced/ });
    expect(advanced).toHaveAttribute('aria-expanded', 'false');
    // A closed section has no list to point at.
    expect(advanced).not.toHaveAttribute('aria-controls');
    fireEvent.click(advanced);
    expect(keys()).toEqual(['adapter', 'min_length', 'mode', 'quality', 'threads', 'careful_rounds']);
    expect(document.getElementById(advanced.getAttribute('aria-controls') ?? '')).toHaveTextContent(/threads/);
    expect(getDefaultStore().get(inspectorSectionsAtom).advanced).toBe(true);
  });

  it('shows the whole label, the raw option name, the default and range, and the description', () => {
    view();
    const minLength = row('min_length');
    expect(within(minLength).getByText('Shortest read kept')).toBeInTheDocument();
    expect(within(minLength).getByText('min_length').tagName).toBe('CODE');
    expect(minLength).toHaveTextContent('Reads shorter than this are dropped');
    expect(minLength).toHaveTextContent('Default: 20 · Range: 0 to 500');
    expect(screen.getByLabelText('Shortest read kept')).toHaveValue('20');
  });

  it('finds a parameter by part of its raw name, its label or its description', () => {
    view();
    const search = screen.getByRole('searchbox', { name: 'Search parameters by name or description' });
    fireEvent.change(search, { target: { value: 'min_len' } });
    expect(keys()).toEqual(['min_length']);
    fireEvent.change(search, { target: { value: 'thread' } });
    // A search looks in the closed sections too.
    expect(keys()).toEqual(['threads']);
    fireEvent.change(search, { target: { value: 'sequence cut' } });
    expect(keys()).toEqual(['adapter']);
    fireEvent.change(search, { target: { value: 'nothing like it' } });
    expect(keys()).toEqual([]);
    expect(screen.getByRole('status')).toHaveTextContent('No parameter matches “nothing like it”');
    // Escape clears the search first, and is claimed so the panel stays open.
    const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    act(() => { search.dispatchEvent(escape); });
    expect(escape.defaultPrevented).toBe(true);
    expect(search).toHaveValue('');
  });

  it('matches every word of a search, raw names with their underscores as spaces', () => {
    const parts = { key: 'min_length', label: 'Shortest read kept', description: '' };
    expect(rowMatches(parts, 'min length')).toBe(true);
    expect(rowMatches(parts, 'SHORTEST kept')).toBe(true);
    expect(rowMatches(parts, 'shortest quality')).toBe(false);
  });

  it('marks a changed value, and Reset puts the default back by removing the stored value', () => {
    const { onParam } = view({ params: { min_length: 50 } });
    expect(row('min_length')).toHaveAttribute('data-changed', 'true');
    expect(within(row('min_length')).getByText('Changed')).toBeInTheDocument();
    expect(row('quality')).not.toHaveAttribute('data-changed');
    expect(within(row('quality')).queryByRole('button', { name: /Reset/ })).toBeNull();
    const reset = within(row('min_length')).getByRole('button', { name: 'Reset Shortest read kept to its default' });
    expect(reset).toHaveAttribute('title', 'Back to the default: 20');
    fireEvent.click(reset);
    expect(onParam).toHaveBeenCalledExactlyOnceWith('min_length', undefined);
  });

  it('keeps an optional parameter on the node with "Show on node"; a required one is always there', () => {
    const { onShowOnNode } = view({ kept: ['quality'] });
    const keep = within(row('min_length')).getByRole('button', { name: 'Show Shortest read kept on the node' });
    expect(keep).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(keep);
    expect(onShowOnNode).toHaveBeenLastCalledWith('min_length', true);
    const kept = within(row('quality')).getByRole('button', { name: 'Show Quality on the node' });
    expect(kept).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(kept);
    expect(onShowOnNode).toHaveBeenLastCalledWith('quality', false);
    expect(within(row('adapter')).queryByRole('button', { name: /on the node/ })).toBeNull();
  });

  it('shows a linked parameter as set by its link, with no field to edit', () => {
    view({ params: { min_length: 50 }, links: new Map([['min_length', { node: 'Read length', output: 'Value' }]]) });
    const linked = row('min_length');
    expect(linked).toHaveAttribute('data-linked', 'true');
    expect(linked).toHaveTextContent('Set by the link from Read length (Value)');
    expect(within(linked).queryByRole('textbox')).toBeNull();
    expect(within(linked).queryByRole('button', { name: /Reset/ })).toBeNull();
  });

  it('says which values a parameter is used with, and which change brought one up', () => {
    getDefaultStore().set(inspectorSectionsAtom, { required: true, optional: true, advanced: true });
    const { rerender } = view();
    const rounds = row('careful_rounds');
    expect(rounds).toHaveAttribute('data-unused', 'true');
    expect(rounds).toHaveTextContent('Used only when Mode is careful');
    expect(within(rounds).queryByRole('textbox')).toBeNull();

    rerender({ mode: 'careful' });
    expect(row('careful_rounds')).not.toHaveAttribute('data-unused');
    expect(row('careful_rounds')).toHaveTextContent('Shown because of Mode');
    expect(screen.getByLabelText('Careful rounds')).toHaveValue('2');
  });

  it('commits a typed value once on Enter, keeping the caret in that field', () => {
    const { onParam } = view();
    const field = screen.getByLabelText('Shortest read kept');
    act(() => field.focus());
    fireEvent.change(field, { target: { value: '35' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(onParam).toHaveBeenCalledExactlyOnceWith('min_length', 35);
    expect(document.activeElement).toBe(field);
  });

  it('reverts an edit on Escape and claims the key, so the panel stays open; Escape with no edit is the panel\'s', () => {
    const { onParam } = view();
    const field = screen.getByLabelText('Adapter');
    act(() => field.focus());
    fireEvent.change(field, { target: { value: 'NNNN' } });
    const first = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    act(() => { field.dispatchEvent(first); });
    expect(first.defaultPrevented).toBe(true);
    expect(field).toHaveValue('AGATCGGAAGAGC');
    const second = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    act(() => { field.dispatchEvent(second); });
    expect(second.defaultPrevented).toBe(false);
    fireEvent.blur(field);
    expect(onParam).not.toHaveBeenCalled();
  });
});

describe('fields of the inspector', () => {
  const generated: NodeMetadata = {
    id: 'generated', display_name: 'Generated tool', category: 'Generated',
    input_types: { optional: {
      count: { type: 'INT' }, choice: { type: 'STRING', options: ['alpha', 'beta'] },
      record: { type: 'JSON' }, enabled: { type: 'BOOLEAN' }, pinned: { type: 'INT', default: 0 }, text: { type: 'STRING' },
      nullable_flag: { type: 'BOOLEAN', default: null },
    } },
  };

  it('preserve unset, explicit zero, false and structured values, and an unedited blur commits nothing', () => {
    const { onParam } = view({ meta: generated, params: defaultsFor(generated) });
    const latest = () => onParam.mock.calls[onParam.mock.calls.length - 1];
    const count = screen.getByLabelText('Count');
    expect(count).toHaveValue('');
    fireEvent.blur(count);
    expect(onParam).not.toHaveBeenCalled();
    fireEvent.change(count, { target: { value: '0' } });
    fireEvent.blur(count);
    expect(latest()).toEqual(['count', 0]);
    fireEvent.change(count, { target: { value: '' } });
    fireEvent.blur(count);
    expect(latest()).toEqual(['count', undefined]);
    expect(screen.getByLabelText('Choice')).toHaveValue('');
    expect(screen.getByLabelText('Nullable flag')).toHaveValue('');
    fireEvent.change(screen.getByLabelText('Enabled'), { target: { value: 'false' } });
    expect(latest()).toEqual(['enabled', false]);
    const record = screen.getByLabelText('Record');
    fireEvent.change(record, { target: { value: '{"forward":true}' } });
    fireEvent.blur(record);
    expect(latest()).toEqual(['record', { forward: true }]);
    fireEvent.change(record, { target: { value: '' } });
    fireEvent.blur(record);
    expect(latest()).toEqual(['record', undefined]);
    expect(record).toBeValid();
    const calls = onParam.mock.calls.length;
    fireEvent.blur(screen.getByLabelText('Text'));
    expect(onParam).toHaveBeenCalledTimes(calls);
  });

  it('follow a value changed from outside (undo, a collaborator) without committing on the next blur', () => {
    const { onParam, rerender } = view({ meta: generated, params: { count: 9, record: { forward: true }, text: 'old' } });
    rerender({});
    expect(screen.getByLabelText('Count')).toHaveValue('');
    expect(screen.getByLabelText('Record')).toHaveValue('');
    expect(screen.getByLabelText('Text')).toHaveValue('');
    fireEvent.blur(screen.getByLabelText('Count'));
    expect(onParam).not.toHaveBeenCalled();
  });

  it('are the controls of the node: a multiline box and a slider', () => {
    const boxes: NodeMetadata = {
      id: 'boxes', display_name: 'Boxes', category: 'Utility',
      input_types: { optional: {
        content: { type: 'STRING', default: '', multiline: true },
        ratio: { type: 'FLOAT', default: 0.5, display: 'slider', min: 0, max: 1, step: 0.1 },
      } },
    };
    const { onParam } = view({ meta: boxes });
    const content = screen.getByLabelText('Content');
    expect(content.tagName).toBe('TEXTAREA');
    expect(screen.getByLabelText('Ratio')).toHaveAttribute('type', 'range');
    fireEvent.change(content, { target: { value: 'first\nsecond' } });
    fireEvent.blur(content);
    expect(onParam).toHaveBeenCalledExactlyOnceWith('content', 'first\nsecond');
  });
});

describe('a node of the catalogue with 94 parameters', () => {
  const meta = normalizeObjectInfo(rawMetadata).mmseqs2_taxonomy_assignment;

  it('lists every parameter that has a field, in its section, the long section laid out as it scrolls', () => {
    getDefaultStore().set(inspectorSectionsAtom, { required: true, optional: true, advanced: true });
    view({ meta });
    const rows = inspectorRows(meta, {}, []);
    expect(rows.length).toBeGreaterThan(40);
    const inSection = (section: string) => rows.filter(entry => entry.section === section).map(entry => entry.key);
    expect(keys()).toEqual([...inSection('required'), ...inSection('optional'), ...inSection('advanced')]);
    expect(inSection('required')).toEqual(['database_type']);
    const advanced = document.querySelector('[data-section="advanced"] .inspector-section-rows')!;
    expect(advanced.classList.contains('is-long')).toBe(true);
    expect(row('comp_bias_corr_scale')).toHaveTextContent('Used only when Dbtype is Amino acids (1)');
  });
});

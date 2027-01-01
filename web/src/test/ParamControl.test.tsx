import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import ParamControl, { type ParamControlVariant } from '../components/canvas/ParamControl';
import { setLanguage } from '../i18n';
import type { InputSpec } from '../types';
import { paramLabel } from '../utils/paramLabels';

beforeAll(() => setLanguage('en'));
afterEach(cleanup);

function control(spec: InputSpec, { value, optional = false, freeText, variant = 'node', pKey = 'min_length' }: {
  value?: unknown; optional?: boolean; freeText?: boolean; variant?: ParamControlVariant; pKey?: string;
} = {}) {
  const onCommit = vi.fn();
  // A node body with a second field, which Enter must not go into.
  render(
    <div className="bio-node-widgets">
      <ParamControl variant={variant} pKey={pKey} spec={spec} value={value} optional={optional} freeText={freeText} onCommit={onCommit} />
      <input aria-label="Next field" />
    </div>,
  );
  return { onCommit, field: screen.getByLabelText(paramLabel(pKey, spec)) as HTMLInputElement };
}

function type(field: HTMLElement, text: string) {
  act(() => field.focus());
  fireEvent.change(field, { target: { value: text } });
}

const length: InputSpec = { type: 'INT', default: 15, min: 0, max: 40 };

describe('a number field', () => {
  it('keeps text that is not a number, says why and commits nothing', () => {
    const { onCommit, field } = control(length);
    for (const [text, message] of [['abc', 'Enter a number, like 1500 or 0.5'], ['1e999', 'Number is too large'], ['7.5', 'Enter a whole number'],
      ['-1', 'Must be at least 0'], ['41', 'Must be at most 40']]) {
      type(field, text);
      fireEvent.blur(field);
      expect(field).toHaveValue(text);
      expect(field).toHaveAttribute('aria-invalid', 'true');
      expect(field).toHaveAccessibleDescription(message);
      expect(screen.getByText(message)).toHaveClass('bio-field-error');
    }
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('commits a valid number, and the reason goes as the text is put right', () => {
    const { onCommit, field } = control(length);
    type(field, 'abc');
    fireEvent.blur(field);
    expect(screen.getByText('Enter a number, like 1500 or 0.5')).toBeInTheDocument();
    act(() => field.focus());
    fireEvent.change(field, { target: { value: '20' } });
    expect(screen.queryByText('Enter a number, like 1500 or 0.5')).toBeNull();
    expect(field).not.toHaveAttribute('aria-invalid');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(20);
  });

  it('commits empty text of an optional field as "use the tool default"', () => {
    const { onCommit, field } = control(length, { value: 20, optional: true });
    expect(field).toHaveAttribute('placeholder', 'Use tool default');
    type(field, '');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(undefined);
  });

  it('stays in the field on Enter while its text is not a number', () => {
    const { onCommit, field } = control(length);
    type(field, '1,000');
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(field).toHaveFocus();
    expect(screen.getByText('Enter a number, like 1500 or 0.5')).toBeInTheDocument();
    fireEvent.change(field, { target: { value: '12' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(12);
    expect(field).not.toHaveFocus();
    expect(screen.getByLabelText('Next field')).not.toHaveFocus();
  });

  it('steps with the arrow keys by its step, within its bounds', () => {
    const { onCommit, field } = control({ type: 'FLOAT', default: 0.5, min: 0, max: 1, step: 0.05 }, { value: 0.9 });
    act(() => field.focus());
    fireEvent.keyDown(field, { key: 'ArrowUp' });
    expect(field).toHaveValue('0.95');
    fireEvent.keyDown(field, { key: 'ArrowUp' });
    fireEvent.keyDown(field, { key: 'ArrowUp' });
    expect(field).toHaveValue('1');
    fireEvent.keyDown(field, { key: 'ArrowDown' });
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(0.95);
  });

  it('puts back on Escape what it held when focused, with its reason, and commits nothing', () => {
    const { onCommit, field } = control(length, { value: 20 });
    type(field, 'abc');
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(field).toHaveValue('20');
    expect(field).not.toHaveFocus();
    expect(field).not.toHaveAttribute('aria-invalid');
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('leaves the field on Enter; focused again, Escape puts back the value Enter committed', () => {
    function Node() {
      const [value, setValue] = useState<unknown>(3);
      return <div className="bio-node-widgets">
        <ParamControl variant="node" pKey="value" spec={{ type: 'INT', default: 0 }} value={value} optional={false} onCommit={setValue} />
      </div>;
    }
    render(<Node />);
    const field = screen.getByLabelText('Value');
    type(field, '12');
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(field).not.toHaveFocus();
    type(field, '13');
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(field).toHaveValue('12');
  });

  it('reports a text that is not a number as an error of the field in the inspector too', () => {
    const { field } = control(length, { variant: 'inspector' });
    type(field, 'abc');
    fireEvent.blur(field);
    expect(field.validity.customError).toBe(true);
    expect(field).toHaveAttribute('aria-invalid', 'true');
  });

  it('is a text field that offers a number keyboard', () => {
    const { field } = control(length, { value: 15 });
    expect(field).toHaveAttribute('type', 'text');
    expect(field).toHaveAttribute('inputmode', 'decimal');
    expect(field).toHaveValue('15');
  });
});

describe('the mark of an edit that is not taken over yet', () => {
  const pending = () => document.querySelector('[data-pending]') !== null;
  const adapter: InputSpec = { type: 'STRING' };
  it.each<[string, InputSpec, unknown, string, string]>([
    ['a number written otherwise', { type: 'INT', default: 4 }, 4, '4.0', '4'],
    ['a number with a zero before it', { type: 'INT', default: 4 }, undefined, '04', '4'],
    ['a text typed and deleted again', adapter, undefined, '', ''],
    ['a list with an empty line', { type: 'STRING', multiple: true }, 'a', 'a\n', 'a'],
  ])('goes with Enter or a click elsewhere also when the stored value stays: %s', (_what, spec, value, text, shown) => {
    for (const variant of ['node', 'inspector'] as const) {
      const { field } = control(spec, { value, optional: true, variant });
      type(field, 'x');
      expect(pending()).toBe(true);
      fireEvent.change(field, { target: { value: text } });
      if (field instanceof HTMLInputElement) fireEvent.keyDown(field, { key: 'Enter' });
      else fireEvent.blur(field);
      expect(pending()).toBe(false);
      expect(field).toHaveValue(shown);
      cleanup();
    }
  });
});

describe('labels and choices', () => {
  it('reads a raw key as words and keeps a label the catalogue gives', () => {
    control({ type: 'STRING' }, { pKey: 'qualified_quality_phred' });
    expect(screen.getByLabelText('Qualified quality Phred')).toBeInTheDocument();
    cleanup();
    control({ type: 'STRING', label: 'Query FASTA' }, { pKey: 'query' });
    expect(screen.getByLabelText('Query FASTA')).toBeInTheDocument();
  });

  it('keeps option values as they are and names the empty choice in the language of the editor', async () => {
    control({ type: 'STRING', options: ['info', 'warn'] }, { pKey: 'log_level', optional: true });
    const select = screen.getByLabelText('Log level');
    expect(Array.from(select.querySelectorAll('option')).map(option => option.textContent)).toEqual(['Use tool default', 'info', 'warn']);
    cleanup();
    await act(() => setLanguage('es'));
    try {
      control({ type: 'BOOLEAN' }, { pKey: 'flag', optional: true });
      expect(Array.from(screen.getByLabelText('Flag').querySelectorAll('option')).map(option => option.textContent))
        .toEqual(['Usar el valor por defecto de la herramienta', 'Verdadero', 'Falso']);
    } finally {
      await act(() => setLanguage('en'));
    }
  });

  it.each<[string, InputSpec, string, unknown]>([
    ['a whole number', { type: 'INT', default: 33, options: [33, 64] }, '64', 64],
    ['a number with a fraction', { type: 'FLOAT', default: 1, options: [0.5, 1] }, '0.5', 0.5],
    ['a number the catalogue writes as text', { type: 'INT', default: 1, options: ['1', '4'] }, '4', 4],
    ['zero', { type: 'INT', default: 1, options: [0, 1] }, '0', 0],
    ['a word in place of a number', { type: 'INT', default: 1, options: ['auto', '1'] }, 'auto', 'auto'],
    ['a text that looks like a number', { type: 'STRING', default: '1', options: ['1', '2'] }, '2', '2'],
    ['an empty text that is a choice', { type: 'STRING', default: 'a', options: ['', 'a'] }, '', ''],
    ['no choice', { type: 'INT', default: 33, options: [33, 64] }, '', undefined],
  ])('commits %s as the catalogue gives it', (_name, spec, picked, expected) => {
    for (const variant of ['node', 'inspector'] as const) {
      const { onCommit, field } = control(spec, { optional: true, variant });
      fireEvent.change(field, { target: { value: picked } });
      expect(onCommit).toHaveBeenCalledExactlyOnceWith(expected);
      cleanup();
    }
  });

  it('shows a choice of a number that is stored as text', () => {
    const { field } = control({ type: 'INT', default: 33, options: [33, 64] }, { value: '64' });
    expect(field).toHaveValue('64');
  });

  it('shows a JSON error under the field and commits nothing', () => {
    const { onCommit, field } = control({ type: 'JSON' }, { pKey: 'record' });
    type(field, '{broken');
    fireEvent.blur(field);
    expect(field).toHaveAccessibleDescription('Enter valid JSON');
    expect(onCommit).not.toHaveBeenCalled();
  });
});

describe('a field whose options do not always hold', () => {
  const reference: InputSpec = { type: 'STRING_LIST', default: [], options: ['adapters', 'phix'], options_when: { source: ['keywords'] } };

  it('is a text field while any text is a value, and stores each name of the text', () => {
    const { onCommit, field } = control(reference, { value: ['/ref/a.fa'], optional: true, freeText: true, pKey: 'reference' });
    expect(field.tagName).toBe('TEXTAREA');
    expect(field).toHaveValue('/ref/a.fa');
    fireEvent.blur(field);
    expect(onCommit).not.toHaveBeenCalled();
    type(field, '/ref/a.fa, /ref/b.fa');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenLastCalledWith(['/ref/a.fa', '/ref/b.fa']);
    type(field, '/ref/a.fa\n/ref/c.fa');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenLastCalledWith(['/ref/a.fa', '/ref/c.fa']);
    type(field, '["/ref/a, b.fa"]');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenLastCalledWith(['/ref/a, b.fa']);
    type(field, ' ');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenLastCalledWith(undefined);
  });

  it('is a choice while only the options count, and shows a text that was stored before', () => {
    const { onCommit, field } = control(reference, { value: ['/ref/a.fa'], optional: true, pKey: 'reference' });
    expect(field.tagName).toBe('SELECT');
    expect(field).toHaveDisplayValue('/ref/a.fa');
    // The file is no choice, so it does not stay beside the name that is chosen.
    fireEvent.change(field, { target: { value: 'phix' } });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(['phix']);
  });

  it('shows one path that was stored before as it is, and offers the names beside it', () => {
    const matrix: InputSpec = { type: 'FILE', default: 'BLOSUM62', options: ['BLOSUM62', 'NUC4.4'], options_when: { source: ['builtin'] } };
    const { onCommit, field } = control(matrix, { value: '/data/own.mat', optional: true, pKey: 'matrix' });
    expect(field).toHaveValue('/data/own.mat');
    fireEvent.change(field, { target: { value: 'NUC4.4' } });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('NUC4.4');
    cleanup();
    const typed = control(matrix, { value: 'BLOSUM62', optional: true, freeText: true, pKey: 'matrix' });
    expect(screen.getByRole('button', { name: 'Browse for Matrix' })).toBeInTheDocument();
    const path = screen.getByRole('textbox', { name: /^Matrix/ });
    type(path, '/data/own.mat');
    fireEvent.blur(path);
    expect(typed.onCommit).toHaveBeenCalledExactlyOnceWith('/data/own.mat');
  });
});

describe('a choice', () => {
  const species: InputSpec = { type: 'STRING', options: ['1', '5'], option_labels: { 1: 'Streptococcus pyogenes', 5: 'Escherichia coli' } };

  it('shows the names the step gives its choices beside the stored values', () => {
    for (const variant of ['node', 'inspector'] as const) {
      const { onCommit, field } = control(species, { value: '5', variant, pKey: 'species_id' });
      expect(field).toHaveDisplayValue('Escherichia coli (5)');
      expect(Array.from(field.querySelectorAll('option')).map(option => option.textContent))
        .toEqual(['Choose a value', 'Streptococcus pyogenes (1)', 'Escherichia coli (5)']);
      fireEvent.change(field, { target: { value: '1' } });
      expect(onCommit).toHaveBeenCalledExactlyOnceWith('1');
      cleanup();
    }
  });

  it('shows the name alone where the stored value is empty', () => {
    const overlap: InputSpec = { type: 'STRING', default: '', options: ['', '0'], option_labels: { '': 'Default of the tool', 0: 'Start inside' } };
    const { onCommit, field } = control(overlap, { value: '0', optional: true, pKey: 'regions_overlap' });
    expect(Array.from(field.querySelectorAll('option')).map(option => option.textContent)).toEqual(['Default of the tool', 'Start inside (0)']);
    fireEvent.change(field, { target: { value: '' } });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('');
  });

  it('that is required and open asks for a value, and is marked once an edit has left it empty', () => {
    function Host() {
      const [value, setValue] = useState<unknown>(undefined);
      return <ParamControl variant="node" pKey="species_id" spec={species} value={value} optional={false} onCommit={setValue} />;
    }
    render(<Host />);
    const field = screen.getByLabelText('Species ID');
    expect(field).toHaveDisplayValue('Choose a value');
    expect(field).toHaveAttribute('aria-required', 'true');
    expect(field).not.toHaveAttribute('aria-invalid');
    fireEvent.change(field, { target: { value: '5' } });
    expect(field).toHaveDisplayValue('Escherichia coli (5)');
    fireEvent.change(field, { target: { value: '' } });
    expect(field).toHaveDisplayValue('Choose a value');
    expect(field).toHaveAttribute('aria-invalid', 'true');
  });
});

describe('a choice of several', () => {
  const outputs: InputSpec = { type: 'STRING_LIST', default: ['tsv', 'gff3'], options: ['tsv', 'gff3', 'plot'] };
  const shown = (field: HTMLElement) => Array.from(field.querySelectorAll('option:not([hidden])')).map(option => option.textContent);

  it('shows every choice that is stored, or else those of the default', () => {
    expect(control(outputs, { value: ['plot', 'tsv'], optional: true, pKey: 'outputs' }).field).toHaveDisplayValue('plot, tsv');
    expect(shown(screen.getByLabelText('Outputs'))).toEqual(['Use tool default', '\u2713 tsv', 'gff3', '\u2713 plot']);
    cleanup();
    expect(control(outputs, { optional: true, pKey: 'outputs' }).field).toHaveDisplayValue('tsv, gff3');
    cleanup();
    // One text, as an older workflow holds it: one name, or names between commas.
    expect(control(outputs, { value: 'gff3', optional: true, pKey: 'outputs' }).field).toHaveDisplayValue('gff3');
    cleanup();
    expect(control(outputs, { value: 'gff3,plot', optional: true, pKey: 'outputs' }).field).toHaveDisplayValue('gff3, plot');
    cleanup();
    expect(control(outputs, { value: [], optional: true, pKey: 'outputs' }).field).toHaveDisplayValue('None');
  });

  it('adds a choice, takes it away when it is chosen again, and goes back to the default', () => {
    for (const [held, picked, expected] of [
      [['tsv'], 'plot', ['tsv', 'plot']], [undefined, 'plot', ['tsv', 'gff3', 'plot']], [['tsv', 'plot'], 'tsv', ['plot']],
      ['gff3', 'tsv', ['gff3', 'tsv']], [['tsv'], 'tsv', []], [['tsv', 'plot'], '', undefined],
    ] as const) {
      const { onCommit, field } = control(outputs, { value: held, optional: true, pKey: 'outputs' });
      fireEvent.change(field, { target: { value: picked } });
      expect(onCommit).toHaveBeenCalledExactlyOnceWith(expected);
      cleanup();
    }
  });

  it('opens on an arrow or a letter, which would add or remove a choice of a closed list', () => {
    const { field } = control(outputs, { value: ['tsv'], optional: true, pKey: 'outputs' });
    const showPicker = vi.fn();
    Object.assign(field, { showPicker });
    for (const key of ['ArrowDown', 'Home', 'p']) expect(fireEvent.keyDown(field, { key })).toBe(false);
    expect(showPicker).toHaveBeenCalledTimes(3);
    // The browser opens the list on these itself, and Tab leaves it.
    for (const init of [{ key: ' ' }, { key: 'Enter' }, { key: 'Tab' }, { key: 'ArrowDown', altKey: true }]) expect(fireEvent.keyDown(field, init)).toBe(true);
    expect(showPicker).toHaveBeenCalledTimes(3);
    cleanup();
    const one = control({ ...outputs, type: 'STRING', default: 'tsv' }, { pKey: 'outputs' }).field;
    expect(fireEvent.keyDown(one, { key: 'ArrowDown' })).toBe(true);
  });
});

describe('a field for several values', () => {
  const names: InputSpec = { type: 'STRING', multiple: true, default: ['Grp1'] };
  const counts: InputSpec = { type: 'INT', multiple: true, default: [1], min: 1 };
  /** What is stored after `text` was typed and the field left. */
  function stored(spec: InputSpec, text: string, value?: unknown) {
    const { onCommit, field } = control(spec, { value, pKey: 'values' });
    type(field, text);
    fireEvent.blur(field);
    const { calls } = onCommit.mock;
    cleanup();
    return calls.map(([committed]) => committed);
  }

  it('says how to type them, on the node and in the inspector', () => {
    for (const variant of ['node', 'inspector'] as const) {
      expect(control(names, { variant, pKey: 'group_names' }).field).toHaveAccessibleDescription('Several values: one per line');
      cleanup();
    }
    expect(control({ ...names, multiple: undefined }, { pKey: 'group_names' }).field).not.toHaveAccessibleDescription();
  });

  it('stores one value on each line as a list, of numbers where the input takes numbers', () => {
    expect(stored(names, 'Control\n  Day 2, late \n\n')).toEqual([['Control', 'Day 2, late']]);
    expect(stored(counts, '3\n4\n')).toEqual([[3, 4]]);
    expect(stored(names, '["Control", "Day 2"]')).toEqual([['Control', 'Day 2']]);
    expect(stored(counts, '[3, 4]')).toEqual([[3, 4]]);
  });

  it('keeps one text one text, as steps that take it apart themselves expect it', () => {
    expect(stored(names, 'red blue')).toEqual(['red blue']);
    expect(stored(names, 'treated1,treated2')).toEqual(['treated1,treated2']);
    expect(stored(names, 'Control\n')).toEqual(['Control']);
    expect(stored(counts, '3')).toEqual([3]);
  });

  it.each(['[ACGT]+', '[12]', '["\']x', '[A-Z]{3,5}'])('keeps the pattern %s a text', pattern => {
    expect(stored(names, pattern)).toEqual([pattern]);
    expect(stored(names, `${pattern}\nN+`)).toEqual([[pattern, 'N+']]);
  });

  it('says why a line is no number, or a list is not complete, and stores nothing', () => {
    for (const [spec, text, reason] of [
      [counts, '3\nmany', 'Enter a number, like 1500 or 0.5'], [counts, '3\n0', 'Must be at least 1'], [counts, '1,000', 'Enter a number, like 1500 or 0.5'],
      [names, '["a", "b"', 'Enter valid JSON'],
    ] as const) {
      const { onCommit, field } = control(spec, { pKey: 'values' });
      type(field, text);
      fireEvent.blur(field);
      expect(field).toHaveValue(text);
      expect(field).toHaveAccessibleDescription(reason);
      expect(onCommit).not.toHaveBeenCalled();
      cleanup();
    }
  });

  it('shows a stored list one value on each line, and a text as it is', () => {
    const shown = (value: unknown, spec = names) => {
      const text = control(spec, { value, pKey: 'values' }).field.value;
      cleanup();
      return text;
    };
    expect(shown(['Control', 'Day 2'])).toBe('Control\nDay 2');
    expect(shown(undefined)).toBe('Grp1');
    expect(shown([])).toBe('');
    expect(shown('red blue')).toBe('red blue');
    expect(shown([3, 4], counts)).toBe('3\n4');
    expect(shown(2, counts)).toBe('2');
    // Shown so that the text, typed again, is the same list.
    expect(shown(['Sample 1'])).toBe('["Sample 1"]');
    expect(shown(['GCA_1', '', 'GCA_3'])).toBe('["GCA_1","","GCA_3"]');
  });

  it('stores nothing when it is only looked at, also with a list in it', () => {
    const { onCommit, field } = control(names, { value: ['Control', 'Day 2'], pKey: 'values' });
    act(() => field.focus());
    fireEvent.blur(field);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('keeps Enter for the next line, and Escape puts back what was there', () => {
    const { onCommit, field } = control(names, { value: ['Control'], pKey: 'values' });
    type(field, 'Control\nTreated');
    expect(fireEvent.keyDown(field, { key: 'Enter' })).toBe(true);
    expect(onCommit).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(field).toHaveValue('Control');
    expect(onCommit).not.toHaveBeenCalled();
  });
});

describe('a slider', () => {
  const ratio: InputSpec = { type: 'FLOAT', min: 0, max: 1, step: 0.1, display: 'slider' };

  it('is drawn only for a number that always has a value; one that is open is typed', () => {
    expect(control({ ...ratio, default: 0.5 }).field).toHaveAttribute('type', 'range');
    cleanup();
    const { field } = control(ratio);
    expect(field).toHaveAttribute('type', 'text');
    expect(field).toHaveAttribute('placeholder', 'Required');
  });
});

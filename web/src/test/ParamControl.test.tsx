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
    expect(field).toHaveAttribute('type', 'text');
    expect(field).toHaveValue('/ref/a.fa');
    fireEvent.blur(field);
    expect(onCommit).not.toHaveBeenCalled();
    type(field, '/ref/a.fa, /ref/b.fa');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenLastCalledWith(['/ref/a.fa', '/ref/b.fa']);
    type(field, ' ');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenLastCalledWith(undefined);
  });

  it('is a choice while only the options count, and shows a text that was stored before', () => {
    const { onCommit, field } = control(reference, { value: ['/ref/a.fa'], optional: true, pKey: 'reference' });
    expect(field.tagName).toBe('SELECT');
    expect(field).toHaveValue('/ref/a.fa');
    fireEvent.change(field, { target: { value: 'phix' } });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('phix');
    cleanup();
    expect(Array.from(control(reference, { value: ['phix'], optional: true, pKey: 'reference' }).field.querySelectorAll('option')).map(option => option.value))
      .toEqual(['', 'adapters', 'phix']);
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

import { describe, expect, it } from 'vitest';
import { stepNumber, validateNumber } from '../utils/paramValidation';

const int = { type: 'INT', min: 0, max: 40 };
const float = { type: 'FLOAT' };

describe('validateNumber', () => {
  it.each([
    ['12', int, 12],
    [' 7 ', int, 7],
    ['0', int, 0],
    ['1e1', int, 10],
    ['-0.5', float, -0.5],
    ['.25', float, 0.25],
    ['3.', float, 3],
    ['+2', float, 2],
    ['1E-3', float, 0.001],
    ['1,5', float, 1.5],
  ])('%s is the number it says', (text, spec, value) => {
    expect(validateNumber(text, spec)).toEqual({ value });
  });

  it('reads empty text as "use the tool default"', () => {
    expect(validateNumber('', int)).toEqual({ value: undefined });
    expect(validateNumber('   ', float)).toEqual({ value: undefined });
  });

  it.each([
    ['abc', float, 'not-a-number'],
    ['-', float, 'not-a-number'],
    ['1.234,5', float, 'not-a-number'],
    ['12abc', float, 'not-a-number'],
    ['Infinity', float, 'not-a-number'],
    ['0x10', float, 'not-a-number'],
    ['1e999', float, 'too-large'],
    ['9007199254740993', { type: 'INT' }, 'too-large'],
    ['7.5', int, 'not-integer'],
    ['-1', int, 'below-min'],
    ['41', int, 'above-max'],
  ])('%s says why it is not committed', (text, spec, error) => {
    expect(validateNumber(text, spec)).toEqual({ error });
  });
});

describe('stepNumber', () => {
  it('steps by the step and stays within the bounds', () => {
    expect(stepNumber(5, 1, 1, int)).toBe(6);
    expect(stepNumber(0, -1, 1, int)).toBe(0);
    expect(stepNumber(40, 1, 1, int)).toBe(40);
  });

  it('does not drift with decimal steps', () => {
    expect(stepNumber(0.2, 1, 0.1, float)).toBe(0.3);
    expect(stepNumber(0.1, 1, 0.05, float)).toBe(0.15);
    expect(stepNumber(1, -1, 1e-3, float)).toBe(0.999);
  });
});

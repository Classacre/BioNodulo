import { describe, expect, it } from 'vitest';
import { CLOCK_PLACEHOLDER, formatClock, formatDateClock, formatDuration, formatElapsed } from '../utils/runTime';

describe('formatDuration', () => {
  it.each([
    [0, '< 0.1 s'],
    [99, '< 0.1 s'],
    [400, '0.4 s'],
    [9_960, '9.9 s'],
    [12_000, '12 s'],
    [59_999, '59 s'],
    [185_000, '3 min 05 s'],
    [4_320_000, '1 h 12 min'],
    [-5, '< 0.1 s'],
    [Number.NaN, '< 0.1 s'],
  ])('%d ms reads %s', (ms, text) => {
    expect(formatDuration(ms, 'en')).toBe(text);
  });

  it('uses the locale decimal separator', () => {
    expect(formatDuration(2_500, 'es')).toBe('2,5 s');
  });
});

describe('formatClock', () => {
  it('shows local time with seconds in the locale format', () => {
    const stamp = '2026-11-12T08:05:09.000Z';
    expect(formatClock(stamp, 'en')).toBe(new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(new Date(stamp)));
    expect(formatClock(stamp, 'en')).not.toBe(stamp.slice(11, 19));
  });

  it('shows a placeholder for a missing or broken time', () => {
    expect(formatClock(undefined)).toBe(CLOCK_PLACEHOLDER);
    expect(formatClock('not a time')).toBe(CLOCK_PLACEHOLDER);
  });

  it('puts the same clock after the date', () => {
    const stamp = '2026-11-12T08:05:09.000Z';
    expect(formatDateClock(stamp, 'en').endsWith(formatClock(stamp, 'en'))).toBe(true);
  });
});

describe('formatElapsed', () => {
  it.each([
    [0, '0:00'],
    [7_400, '0:07'],
    [750_000, '12:30'],
    [3_729_000, '1:02:09'],
  ])('%d ms reads %s', (ms, text) => {
    expect(formatElapsed(ms)).toBe(text);
  });
});

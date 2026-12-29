import { describe, expect, it } from 'vitest';
import { judge, readBaseline, readReport } from '../../scripts/test-types.mjs';

const error = (file: string, code = 2322) => `${file}(3,7): error TS${code}: Type 'string' is not assignable to type 'number'.`;
const output = [
  error('src/test/a.test.ts'),
  "  Types of property 'x' are incompatible.",
  error('e2e/b.spec.ts'),
  error('e2e/b.spec.ts', 7006),
  '',
].join('\r\n');

describe('the ceiling for type errors in the tests', () => {
  it('counts errors, not their further lines, and names the worst files first', () => {
    expect(readReport(2, output)).toEqual({ count: 3, files: [['e2e/b.spec.ts', 2], ['src/test/a.test.ts', 1]] });
    expect(readReport(0, '')).toEqual({ count: 0, files: [] });
  });

  it('fails when the count grows and lists the files', () => {
    const { ok, message } = judge(readReport(2, output), 2);
    expect(ok).toBe(false);
    expect(message).toMatch(/from 2 to 3/);
    expect(message).toMatch(/2 {2}e2e\/b\.spec\.ts\n {2}1 {2}src\/test\/a\.test\.ts/);
  });

  it('passes at the baseline, and below it says how to lower the number', () => {
    expect(judge(readReport(2, output), 3)).toEqual({ ok: true, message: 'Type errors in the tests steady at 3.' });
    const { ok, message } = judge(readReport(2, output), 5);
    expect(ok).toBe(true);
    expect(message).toMatch(/from 5 to 3.*--update/);
  });

  it.each<[string, number | null, string]>([
    ['a configuration that cannot be read', 1, "error TS5083: Cannot read file 'tsconfig.json'."],
    ['an error without a file beside counted ones', 2, `${output}error TS2688: Cannot find type definition file for 'node'.`],
    ['a crash without an error', 134, 'FATAL ERROR: JavaScript heap out of memory'],
    ['a crash after some errors', 134, output],
    ['a compiler that was stopped', null, ''],
    ['a failure that names no error', 2, ''],
    ['a file that cannot be parsed', 2, error('src/test/a.test.ts', 1005)],
  ])('fails after %s, whatever the count', (_what, status, text) => {
    expect(judge(readReport(status, text), 1000).ok).toBe(false);
  });

  it('reads the number below the comments and refuses a file without one', () => {
    expect(readBaseline('# Only down.\n\n185\n')).toBe(185);
    expect(() => readBaseline('# Only down.\n')).toThrow('no number');
    expect(() => readBaseline('many\n')).toThrow('no number');
  });
});

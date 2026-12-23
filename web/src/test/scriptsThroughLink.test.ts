import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmdirSync, symlinkSync, unlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

const scripts = resolve(__dirname, '../../scripts');
let folder: string;
let link: string;

beforeAll(() => {
  folder = mkdtempSync(join(tmpdir(), 'scripts-linked-'));
  link = join(folder, 'scripts');
  // A junction needs no special right on Windows; elsewhere the type is ignored.
  symlinkSync(scripts, link, 'junction');
});

afterAll(() => {
  unlinkSync(link);
  rmdirSync(folder);
});

// A script that does not recognise its own path does nothing and exits 0, which
// passes for a check that found nothing. checkBundleSize.test.ts covers
// check-bundle-size.mjs; find-unused-css.mjs and gen-curated-template-inputs.mjs
// ask the same startedDirectly().
describe('scripts started through a linked folder', () => {
  const start = (name: string) => spawnSync(process.execPath, [join(link, name)], { encoding: 'utf8' });

  it('runs css-diff', () => {
    const { status, stderr } = start('css-diff.mjs');
    expect(stderr).toContain('usage: node scripts/css-diff.mjs');
    expect(status).toBe(64);
  });

  it('runs i18n-lint', () => {
    const { stdout, stderr } = start('i18n-lint.mjs');
    expect(stdout + stderr).toContain('i18n lint:');
  }, 30_000);
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./release-notes.mjs', import.meta.url));
const releases = new URL('../../docs/releases/', import.meta.url);

function run(...args) {
  const folder = mkdtempSync(join(tmpdir(), 'bionodulo-notes-'));
  const output = join(folder, 'output');
  try {
    const result = spawnSync(process.execPath, [script, ...args], {
      encoding: 'utf8', env: { ...process.env, GITHUB_OUTPUT: output },
    });
    return { ...result, output: existsSync(output) ? readFileSync(output, 'utf8') : null };
  } finally { rmSync(folder, { recursive: true, force: true }); }
}
/** The value GitHub reads from a multi-line `name<<delimiter` step output. */
function notesIn(output) {
  const [, delimiter, value] = /^notes<<(\S+)\n([\s\S]*)\n\1\n$/.exec(output);
  assert.ok(!value.split('\n').includes(delimiter));
  return value;
}

test('the notes of the tagged version become the release body, whole', () => {
  const { status, output, stdout } = run('--tag', 'desktop-v0.1.1-alpha.8');
  assert.equal(status, 0);
  assert.equal(notesIn(output), readFileSync(new URL('0.1.1-alpha.8.md', releases), 'utf8').trim());
  assert.doesNotMatch(stdout, /::warning::/);
});

test('a version without notes is released with an empty body and a warning', () => {
  const { status, output, stdout } = run('--tag', 'desktop-v0.0.0-none.1');
  assert.equal(status, 0);
  assert.equal(notesIn(output), '');
  assert.match(stdout, /^::warning::docs\/releases\/0\.0\.0-none\.1\.md is missing/m);
});

test('anything but a desktop version tag is refused before a path is built from it', () => {
  for (const args of [[], ['--tag'], ['--tag', 'main'], ['--tag', 'desktop-v../../README'],
    ['--tag', 'desktop-v0.1.1-../../../README'], ['--tag', 'desktop-v0.1.1\n::warning::x'], ['0.1.1-alpha.8']]) {
    const { status, output, stdout } = run(...args);
    assert.equal(status, 1, JSON.stringify(args));
    assert.equal(output, null);
    assert.equal(stdout, '');
  }
});

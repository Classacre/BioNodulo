import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./release-needed.mjs', import.meta.url));
const INSTALLERS = [
  'BioNodulo_1.2.3_x64-setup.exe',
  'BioNodulo_1.2.3_amd64.deb',
  'BioNodulo_1.2.3_x64.dmg',
  'BioNodulo_1.2.3_aarch64.dmg',
];
const SIGNATURES = INSTALLERS.map(name => `${name}.sig`);

function run(assets, args = ['--tag', 'desktop-v1.2.3']) {
  const directory = mkdtempSync(join(tmpdir(), 'release-needed-'));
  const output = join(directory, 'output');
  writeFileSync(output, '');
  try {
    const { status, stdout, stderr } = spawnSync(process.execPath, [script, ...args], {
      input: assets,
      encoding: 'utf8',
      env: { ...process.env, GITHUB_OUTPUT: output },
    });
    return { status, stdout, stderr, output: readFileSync(output, 'utf8') };
  } finally {
    rmSync(directory, { recursive: true });
  }
}

// A tag without a release and a release without files both give no name; the
// shell adds a line break to either.
for (const [what, assets] of [['no input', ''], ['one empty line', '\n']]) {
  test(`a tag alone is not a release (${what})`, () => {
    const { status, stdout, output } = run(assets);
    assert.equal(status, 0);
    assert.equal(output, 'needed=true\n');
    assert.match(stdout, /desktop-v1\.2\.3 has no release yet/);
  });
}

for (const missing of INSTALLERS) {
  test(`a release without ${missing} is needed again`, () => {
    const names = [...INSTALLERS.filter(name => name !== missing), 'latest.json'];
    const { status, stdout, output } = run(`${names.join('\n')}\n`);
    assert.equal(status, 0);
    assert.equal(output, 'needed=true\n');
    assert.match(stdout, new RegExp(`missing: \\S*${missing.slice('BioNodulo_1.2.3'.length)} \\([^)]+\\)\\n`));
  });
}

test('a signature does not stand for its installer', () => {
  const [setup, ...others] = INSTALLERS;
  const { stdout, output } = run([...others, ...SIGNATURES].join('\n'));
  assert.equal(output, 'needed=true\n');
  assert.match(stdout, new RegExp(`missing: ${setup.slice('BioNodulo_1.2.3'.length)}`));
});

test('a release with every installer is not made again', () => {
  for (const lineBreak of ['\n', '\r\n']) {
    const { status, stdout, output } = run([...SIGNATURES, ...INSTALLERS, 'latest.json', ''].join(lineBreak));
    assert.equal(status, 0);
    assert.equal(output, 'needed=false\n');
    assert.match(stdout, /released with every installer/);
  }
});

test('without a proper tag it answers nothing', () => {
  for (const args of [[], ['--tag'], ['--tag', '1.2.3'], ['--tag', 'desktop-v'], ['--tag', 'desktop-v1.2.3 x'], ['desktop-v1.2.3']]) {
    const { status, stderr, output } = run(INSTALLERS.join('\n'), args);
    assert.equal(status, 1, args.join(' '));
    assert.equal(output, '');
    assert.match(stderr, /Usage/);
  }
});

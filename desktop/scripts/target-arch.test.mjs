import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import { assertTargetArch, machOArch, targetArch } from './target-arch.mjs';

const program = (processor) => {
  const head = Buffer.alloc(32);
  head.writeUInt32LE(0xfeedfacf, 0);
  head.writeUInt32LE(processor, 4);
  return head;
};
const INTEL = program(0x01000007);
const APPLE = program(0x0100000c);

test('the target is what the build names, and only without a name the machine it runs on', () => {
  assert.equal(targetArch({ BIONODULO_TARGET_ARCH: 'x64' }, 'arm64'), 'x64');
  assert.equal(targetArch({ BIONODULO_TARGET_ARCH: 'x86_64' }, 'arm64'), 'x64');
  assert.equal(targetArch({ BIONODULO_TARGET_ARCH: 'arm64' }, 'x64'), 'arm64');
  // The matrix of the release gives an empty text on Linux and Windows.
  assert.equal(targetArch({ BIONODULO_TARGET_ARCH: '' }, 'arm64'), 'arm64');
  assert.equal(targetArch({}, 'x64'), 'x64');
  assert.throws(() => targetArch({ BIONODULO_TARGET_ARCH: 'intel' }, 'arm64'), /one of arm64/);
});

test('an installer for Intel refuses a program for Apple silicon, and the other way round', async (t) => {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'target-arch-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'uv');

  await writeFile(file, APPLE);
  assert.equal(await machOArch(file), 'arm64');
  await assertTargetArch(file, { platform: 'darwin', wanted: 'arm64' });
  await assert.rejects(assertTargetArch(file, { platform: 'darwin', wanted: 'x64' }), /for arm64, and the installer is for x64/);

  await writeFile(file, INTEL);
  await assertTargetArch(file, { platform: 'darwin', wanted: 'x64' });
  await assert.rejects(assertTargetArch(file, { platform: 'darwin', wanted: 'arm64' }), /for x64/);

  await writeFile(file, '#!/bin/sh\n');
  await assert.rejects(assertTargetArch(file, { platform: 'darwin', wanted: 'arm64' }), /unknown processor/);
  await assertTargetArch(file, { platform: 'linux', wanted: 'x64' });
});

test('both macOS installers of the release name their processor', async () => {
  const workflow = await readFile(new URL('../../.github/workflows/desktop-release.yml', import.meta.url), 'utf8');
  assert.match(workflow, /--target aarch64-apple-darwin", arch: arm64 \}/);
  assert.match(workflow, /--target x86_64-apple-darwin", arch: x64 \}/);
  assert.match(workflow, /BIONODULO_TARGET_ARCH: \$\{\{ matrix\.arch \}\}/);
});

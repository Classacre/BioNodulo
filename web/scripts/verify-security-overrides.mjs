// Clerk v6.39 removed the unused Solana/mobile-wallet dependency chain that
// pulled native Metro tooling (and vulnerable braces) into this browser app.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Clerk } from '@clerk/clerk-js';

assert.equal(typeof Clerk, 'function');
assert.throws(() => new Clerk('invalid'), /publishableKey.*invalid/);

const lock = JSON.parse(readFileSync(new URL('../package-lock.json', import.meta.url), 'utf8'));
const removed = ['@solana/web3.js', '@solana/wallet-adapter-react', 'react-native', 'metro'];
for (const name of removed) {
  assert.equal(Object.entries(lock.packages).some(([path, entry]) =>
    !entry.dev && (path === `node_modules/${name}` || path.endsWith(`/node_modules/${name}`))), false,
  `Unused native wallet dependency ${name} must not return to the production tree`);
}
// First version of each package without the advisories npm audit reported for
// the production tree. The weekly audit.yml is the real check; this table only
// keeps these fixes from being lost when the lock is changed later.
// i18next is part of the start-up JavaScript and grows by about 7 kB in 26.7,
// so package.json holds it at 26.3 with a tilde range.
const FIXED_IN = {
  '@hono/node-server': '2.1.6',
  'body-parser': '2.4.0',
  'cross-spawn': '7.1.1',
  'fast-uri': '3.1.9',
  hono: '4.13.26',
  i18next: '26.3.4',
  qs: '6.16.1',
  semver: '6.3.2',
  viem: '2.58.9',
  ws: '8.23.0',
  zod: '4.6.6',
};
// A copy npm audit cannot see. @clerk/clerk-js publishes its own viem inside
// its files, so the lock names only the viem of the editor's own tree and an
// override in package.json cannot reach it; the part of the editor that loads
// the sign-in library carries that bundled code, and only a newer
// @clerk/clerk-js can replace it. While it is older than FIXED_IN.viem, the
// exact pair of versions has to be recorded here, so the next Clerk bump fails
// this check and re-opens the question.
const BUNDLED_VIEM_EXCEPTION = { clerk: '6.39.0', viem: '2.38.6' };
// The bundle writes the version as "viem@2.38.6", and in the legacy browser
// chunk as "viem@".concat("2.38.6").
const BUNDLED_VIEM = /viem@(?:"\.concat\(")?(\d+\.\d+\.\d+[0-9A-Za-z.-]*)/g;

function bundledViemVersions(dist) {
  const found = new Set();
  for (const entry of readdirSync(dist, { withFileTypes: true, recursive: true })) {
    if (!entry.isFile() || !/\.m?js$/.test(entry.name)) continue;
    const text = readFileSync(join(entry.parentPath ?? entry.path, entry.name), 'utf8');
    for (const [, version] of text.matchAll(BUNDLED_VIEM)) found.add(version);
  }
  return [...found].sort();
}

const isOlder = (version, minimum) => {
  const [have, need] = [version, minimum].map((text) => text.split('-')[0].split('.').map(Number));
  const part = need.findIndex((value, index) => have[index] !== value);
  // A prerelease of the fixed version comes before the fixed version.
  return part === -1 ? version.includes('-') : have[part] < need[part];
};
const outdated = Object.entries(lock.packages).flatMap(([path, entry]) => {
  const name = path.split('node_modules/').at(-1);
  const minimum = Object.hasOwn(FIXED_IN, name) ? FIXED_IN[name] : undefined;
  return minimum && !entry.dev && isOlder(entry.version, minimum)
    ? [`${name} at ${path} is ${entry.version}, fixed in ${minimum}`]
    : [];
});
assert.deepEqual(outdated, [], `Production packages with a known advisory:\n${outdated.join('\n')}`);

const clerkInLock = lock.packages['node_modules/@clerk/clerk-js']?.version;
const dist = fileURLToPath(new URL('../node_modules/@clerk/clerk-js/dist', import.meta.url));
const bundledViem = bundledViemVersions(dist);
assert.notDeepEqual(bundledViem, [],
  'No viem@<version> marker is left in the installed @clerk/clerk-js: a later Clerk may have stopped writing it, '
  + 'so this check can no longer see that copy. Read the bundled version by hand and update this check.');
const stillOld = bundledViem.filter((version) => isOlder(version, FIXED_IN.viem));
assert.deepEqual(
  stillOld.filter((version) => !(version === BUNDLED_VIEM_EXCEPTION.viem && clerkInLock === BUNDLED_VIEM_EXCEPTION.clerk)),
  [],
  `@clerk/clerk-js ${clerkInLock} bundles viem ${stillOld.join(', ')}, older than ${FIXED_IN.viem}, and no recorded `
  + `exception names that pair (recorded: clerk-js ${BUNDLED_VIEM_EXCEPTION.clerk} with viem ${BUNDLED_VIEM_EXCEPTION.viem}). `
  + 'npm audit cannot see this copy and package.json overrides cannot reach it: either update @clerk/clerk-js, or '
  + 'record the new pair here after reading the advisory again.');
console.log(`Clerk imports and validates publishable keys; the unused Solana/React Native/Metro production tree is absent. `
  + `@clerk/clerk-js ${clerkInLock} bundles viem ${bundledViem.join(', ')}. No external request was made.`);
// The browser SDK installs background timers even when key validation throws.
// Every assertion above is synchronous; end this standalone Node smoke check.
process.exit(0);

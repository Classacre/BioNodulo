// Clerk v6.39 removed the unused Solana/mobile-wallet dependency chain that
// pulled native Metro tooling (and vulnerable braces) into this browser app.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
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
console.log('Clerk imports and validates publishable keys; the unused Solana/React Native/Metro production tree is absent. No external request was made.');
// The browser SDK installs background timers even when key validation throws.
// Every assertion above is synchronous; end this standalone Node smoke check.
process.exit(0);

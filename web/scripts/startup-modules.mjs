#!/usr/bin/env node
// Names the editor's own modules that the start-up JavaScript grew by.
//
//   node scripts/startup-modules.mjs            what grew since startup-modules.json was written
//   node scripts/startup-modules.mjs --write    writes startup-modules.json anew
//
// check-bundle-size.mjs prints the same list above its total. It never fails a
// check: it shows a change what it put on the start-up path, so that a module
// only a dialog or a menu needs is seen when it arrives. Write the list anew
// only together with BUDGET_BYTES, never to make a change look smaller.
//
// The modules are the static import closure of START_UP_ROOTS, as in
// i18n-lint.mjs. Each is minified alone, so the numbers are a little above
// what the build makes of them. Packages are not listed: the large ones have
// chunks of their own in the list of check-bundle-size.mjs, a small one shows only
// in the size of the App chunk.
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { START_UP_ROOTS, scanSource } from './i18n-lint.mjs';
import { startedDirectly } from './started-directly.mjs';

const webRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const listFile = join(webRoot, 'scripts', 'startup-modules.json');
const SHOWN = 10;
// Smaller changes are noise.
const LEAST_BYTES = 100;

/** Every source file reachable from the start-up roots through static imports. */
export function startUpFiles(roots = START_UP_ROOTS) {
  const seen = new Set();
  const stack = [...roots];
  while (stack.length > 0) {
    const file = stack.pop();
    if (seen.has(file)) continue;
    seen.add(file);
    stack.push(...scanSource([file]).modules.get(file).imports);
  }
  return [...seen].sort();
}

/** Minified bytes of every source module on the start-up path, by its path below web/. */
export async function startUpModules() {
  const { transformWithEsbuild } = await import('vite');
  const sizes = await Promise.all(startUpFiles().map(async file => {
    const { code } = await transformWithEsbuild(readFileSync(file, 'utf8'), file, { minify: true, sourcemap: false });
    return [relative(webRoot, file).split(sep).join('/'), Buffer.byteLength(code)];
  }));
  return Object.fromEntries(sizes);
}

/** The modules that grew or came, largest first. */
export function grown(now, then) {
  return Object.entries(now)
    .map(([file, bytes]) => ({ file, bytes, by: bytes - (then[file] ?? 0), isNew: !(file in then) }))
    .filter(item => item.by >= LEAST_BYTES)
    .sort((a, b) => b.by - a.by || (a.file < b.file ? -1 : 1));
}

/** The lines check-bundle-size.mjs prints above its total. */
export async function growthReport() {
  const list = JSON.parse(readFileSync(listFile, 'utf8'));
  const items = grown(await startUpModules(), list.modules);
  const kB = bytes => (bytes / 1024).toFixed(1);
  if (items.length === 0) return [`No start-up module grew since ${list.date}.`];
  return [
    `Start-up modules that grew most since ${list.date} (kB, minified alone):`,
    ...items.slice(0, SHOWN).map(item => `  +${kB(item.by)} ${item.file}${item.isNew ? ' (new at start-up)' : ''}`),
    ...(items.length > SHOWN ? [`  and ${items.length - SHOWN} more`] : []),
  ];
}

if (startedDirectly(import.meta.url)) {
  if (process.argv.includes('--write')) {
    const list = { date: new Date().toISOString().slice(0, 10), modules: await startUpModules() };
    writeFileSync(listFile, `${JSON.stringify(list, null, 1)}\n`);
    console.log(`${Object.keys(list.modules).length} start-up modules written to scripts/startup-modules.json`);
  } else {
    for (const line of await growthReport()) console.log(line);
  }
}

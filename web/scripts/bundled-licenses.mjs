// The licenses of the packages inside the editor build.
//
// Vite writes the list of the packages it bundles (build.license in
// vite.config.ts). It cannot see into @clerk/clerk-js, which comes as one file
// that already holds its dependencies: this plugin adds those, as
// package-lock.json resolves them, and stops the build at a package without a
// text.
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

export const LICENSES_FILE = 'third-party-licenses.md';
const PACKED_IN_ADVANCE = 'node_modules/@clerk/clerk-js';

const packageName = key => key.slice(key.lastIndexOf('node_modules/') + 'node_modules/'.length);

/** The lock file's key of `name` as the package at `from` finds it: in its own node_modules, or in one above. */
function resolveInLock(packages, from, name) {
  for (let base = from; ; base = base.slice(0, Math.max(0, base.lastIndexOf('/node_modules/')))) {
    const key = `${base ? `${base}/` : ''}node_modules/${name}`;
    if (packages[key]) return key;
    if (!base) return undefined;
  }
}

/** The lock file's keys of a package and everything it depends on. */
export function withDependencies(packages, root) {
  const seen = new Set();
  const ahead = [root];
  while (ahead.length) {
    const key = ahead.pop();
    if (seen.has(key)) continue;
    seen.add(key);
    const { dependencies, optionalDependencies } = packages[key];
    for (const name of Object.keys({ ...dependencies, ...optionalDependencies })) {
      const found = resolveInLock(packages, key, name);
      if (found) ahead.push(found);
    }
  }
  return [...seen];
}

/** The license text of an installed package: its license file, or the part of its README about the license. */
export function licenseText(folder) {
  const files = readdirSync(folder);
  const file = files.find(name => /^(licen[sc]e|copying)/i.test(name));
  if (file) return readFileSync(join(folder, file), 'utf8').trim();
  const readme = files.find(name => /^readme/i.test(name));
  const section = readme && /^#+[^\n]*\blicen[sc]e\b[^\n]*\n([\s\S]*?copyright[\s\S]*)/im.exec(readFileSync(join(folder, readme), 'utf8'));
  return section ? section[1].trim() : '';
}

/** The text of a package that brings none, from bionodulo/licenses/editor/. */
function addedText(webRoot, name) {
  const file = join(webRoot, '../bionodulo/licenses/editor', `${name.replace('/', '__')}.txt`);
  return existsSync(file) ? readFileSync(file, 'utf8').trim() : '';
}

const HEADING = /^(## \S+ - \d\S*(?: \(.*\))?)$/m;

/** Vite's list, completed. Throws when a package in it has no text. */
export function completeList(list, webRoot) {
  const { packages } = JSON.parse(readFileSync(join(webRoot, 'package-lock.json'), 'utf8'));
  const [intro, ...parts] = list.trimEnd().split(HEADING);
  const texts = new Map();
  for (let i = 0; i < parts.length; i += 2) texts.set(parts[i], parts[i + 1].trim());

  for (const key of withDependencies(packages, PACKED_IN_ADVANCE).sort()) {
    const { version, license } = packages[key];
    const heading = `## ${packageName(key)} - ${version}${license ? ` (${license})` : ''}`;
    if (!texts.has(heading)) texts.set(heading, licenseText(join(webRoot, key)));
  }
  const without = [];
  for (const [heading, text] of texts) {
    if (text) continue;
    const added = addedText(webRoot, heading.split(' ')[1]);
    if (added) texts.set(heading, added);
    else without.push(heading.slice(3));
  }
  if (without.length) {
    throw new Error(`No license text for ${without.join(', ')}: put the text from its repository into bionodulo/licenses/editor/`);
  }
  return `${intro.trimEnd()}\n\n${[...texts].map(([heading, text]) => `${heading}\n\n${text}\n`).join('\n')}`;
}

/** The Vite plugin. */
export function packedLicenses(webRoot) {
  return {
    name: 'bionodulo-packed-licenses',
    generateBundle: {
      // After Vite's own plugin, which emits the list in the same hook.
      order: 'post',
      handler(_options, bundle) {
        const list = bundle[LICENSES_FILE];
        if (!list) this.error(`Vite wrote no ${LICENSES_FILE}`);
        list.source = completeList(String(list.source), webRoot);
      },
    },
  };
}

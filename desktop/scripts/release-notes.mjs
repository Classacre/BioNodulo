/**
 * Hand docs/releases/<version>.md to the release workflow as the step output
 * `notes`: node release-notes.mjs --tag desktop-v<version>
 *
 * A version without that file is released without notes, with a warning on the
 * run, so a forgotten file never blocks a release.
 */
import { randomUUID } from 'node:crypto';
import { appendFileSync, existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const [option, tag = ''] = process.argv.slice(2);
// The version becomes part of a path, so it may hold nothing but a version.
const version = /^desktop-v(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$/.exec(tag)?.[1];

if (option !== '--tag' || !version) {
  console.error('Usage: node release-notes.mjs --tag desktop-v<version>');
  process.exitCode = 1;
} else {
  const file = `docs/releases/${version}.md`;
  const path = join(root, file);
  const notes = existsSync(path) ? readFileSync(path, 'utf8').trim() : '';
  if (notes) console.log(`Release notes: ${file}`);
  else console.log(`::warning::${file} is missing or empty: this release will have no notes.`);
  // The random delimiter keeps any line of the file from ending the output early.
  const end = `notes-${randomUUID()}`;
  if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, `notes<<${end}\n${notes}\n${end}\n`);
}

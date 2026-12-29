/**
 * Decide whether a version still has to be released, and hand the answer to CI
 * as the step output `needed`. The names of the release's files come on
 * standard input, one per line; none when there is no release:
 * node release-needed.mjs --tag desktop-v<version>
 *
 * A tag alone is not evidence of a release. tauri-action creates the tag before
 * the builds of the platforms finish, so a cancelled or failed build leaves a
 * tagged release without some of them: that is how alpha.16 shipped without a
 * Windows installer and could never be retried. Every platform's installer must
 * be there.
 */
import { appendFileSync, readFileSync } from 'node:fs';

const INSTALLERS = {
  '_x64-setup.exe': 'Windows',
  '_amd64.deb': 'Linux',
  '_x64.dmg': 'macOS Intel',
  '_aarch64.dmg': 'macOS Apple silicon',
};

const [option, tag = ''] = process.argv.slice(2);

if (option !== '--tag' || !/^desktop-v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(tag)) {
  console.error('Usage: node release-needed.mjs --tag desktop-v<version> < names of the release files');
  process.exitCode = 1;
} else {
  const assets = readFileSync(0, 'utf8').split(/\r?\n/).filter(Boolean);
  // By the end of the name: each installer has a signature beside it, called
  // <installer>.sig, that is no installer.
  const missing = Object.entries(INSTALLERS)
    .filter(([ending]) => !assets.some(name => name.endsWith(ending)))
    .map(([ending, platform]) => `${ending} (${platform})`);
  if (assets.length === 0) {
    console.log(`${tag} has no release yet.`);
  } else if (missing.length > 0) {
    console.log(`${tag} is published but incomplete; missing: ${missing.join(', ')}`);
    console.log('Re-running so the absent installers are uploaded.');
  } else {
    console.log(`${tag} is released with every installer.`);
  }
  if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, `needed=${missing.length > 0}\n`);
}

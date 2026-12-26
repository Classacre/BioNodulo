import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { completeList, LICENSES_FILE, packedLicenses } from '../../scripts/bundled-licenses.mjs';

const dirs: string[] = [];
afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

const clerk = 'node_modules/@clerk/clerk-js';

/** A checkout with a lock file and installed packages; returns its web folder. */
function checkout(packages: Record<string, { version: string; license?: string; dependencies?: Record<string, string> }>, files: Record<string, string>): string {
  const root = mkdtempSync(join(tmpdir(), 'bundled-licenses-'));
  dirs.push(root);
  const web = join(root, 'web');
  for (const key of Object.keys(packages)) mkdirSync(join(web, key), { recursive: true });
  for (const [name, text] of Object.entries({ 'web/package-lock.json': JSON.stringify({ packages }), ...files })) {
    mkdirSync(dirname(join(root, name)), { recursive: true });
    writeFileSync(join(root, name), text);
  }
  return web;
}

const viteList = '# Licenses\n\nThe app bundles these:\n\n## react - 19.0.0 (MIT)\n\nCopyright Meta\n';

describe('the licenses of the packages inside the editor build', () => {
  it('adds what the Clerk file already holds, each package at the version its user gets', () => {
    const web = checkout(
      {
        [clerk]: { version: '6.0.0', license: 'MIT', dependencies: { curves: '1', readme: '1', react: '19' } },
        'node_modules/curves': { version: '1.0.0', license: 'MIT', dependencies: { hashes: '1' } },
        'node_modules/curves/node_modules/hashes': { version: '1.4.0', license: 'MIT', dependencies: { curves: '1' } },
        'node_modules/hashes': { version: '2.0.0', license: 'MIT' },
        'node_modules/readme': { version: '0.4.1', license: 'BSD-2-Clause' },
        'node_modules/react': { version: '19.0.0', license: 'MIT' },
      },
      {
        [`web/${clerk}/LICENSE`]: 'Copyright Clerk',
        'web/node_modules/curves/license': 'Copyright Curves',
        'web/node_modules/curves/node_modules/hashes/LICENCE.md': 'Copyright Hashes',
        'web/node_modules/readme/README.md': '# Readme\n\nUse it.\n\n## License\n\nCopyright (c) Readme\nTerms\n',
      },
    );

    const list = completeList(viteList, web);

    expect(list.startsWith(viteList)).toBe(true);
    expect(list).toContain('\n## @clerk/clerk-js - 6.0.0 (MIT)\n\nCopyright Clerk\n');
    expect(list).toContain('\n## hashes - 1.4.0 (MIT)\n\nCopyright Hashes\n');
    expect(list).toContain('\n## readme - 0.4.1 (BSD-2-Clause)\n\nCopyright (c) Readme\nTerms\n');
    expect(list).not.toContain('hashes - 2.0.0');
    expect(list.match(/## react - /g)).toHaveLength(1);
  });

  it('takes a missing text from bionodulo/licenses/editor and stops without one', () => {
    const packages = { [clerk]: { version: '6.0.0', license: 'MIT' } };
    const list = `${viteList}\n## @scope/silent - 1.0.0 (MIT)\n`;
    const files = { [`web/${clerk}/LICENSE`]: 'Copyright Clerk' };

    expect(() => completeList(list, checkout(packages, files))).toThrow('No license text for @scope/silent - 1.0.0 (MIT)');

    const web = checkout(packages, { ...files, 'bionodulo/licenses/editor/@scope__silent.txt': 'Copyright Silent' });
    expect(completeList(list, web)).toContain('## @scope/silent - 1.0.0 (MIT)\n\nCopyright Silent\n');
  });

  it('finds a text for every package that the Clerk file holds today', () => {
    const list = completeList(viteList, resolve(__dirname, '../..'));
    expect(list.match(/^## \S+ - \d/gm)!.length).toBeGreaterThan(30);
  });

  it('is part of the build, after Vite has written its list', () => {
    const config = readFileSync(resolve(__dirname, '../../vite.config.ts'), 'utf8');
    expect(config).toContain('license: { fileName: LICENSES_FILE }');
    expect(config).toContain('packedLicenses(__dirname)');
    expect(LICENSES_FILE).toBe('third-party-licenses.md');
    expect(packedLicenses('.').generateBundle.order).toBe('post');
  });
});

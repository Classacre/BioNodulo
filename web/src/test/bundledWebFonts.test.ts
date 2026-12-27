// The editor serves its own fonts: nothing it loads asks a font host of
// Google, and every file a @font-face names is in the app.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const web = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (path: string) => readFileSync(join(web, path), 'utf8');

const RESET = read('src/styles/reset.css');
const FONT_FILES = ['inter-latin.woff2', 'inter-latin-ext.woff2', 'jetbrains-mono-latin.woff2', 'jetbrains-mono-latin-ext.woff2'];

/** Every source file of the editor, its styles and its page. */
function sources(): string[] {
  const found: string[] = ['index.html'];
  const walk = (folder: string) => {
    for (const entry of readdirSync(join(web, folder), { withFileTypes: true })) {
      const path = `${folder}/${entry.name}`;
      if (entry.isDirectory()) walk(path);
      else if (/\.(?:tsx?|css|html)$/.test(entry.name)) found.push(path);
    }
  };
  walk('src');
  return found;
}

describe('the fonts the editor ships', () => {
  it('is what web/src/assets/fonts holds', () => {
    expect(readdirSync(join(web, 'src/assets/fonts')).sort()).toEqual([...FONT_FILES].sort());
  });

  // The backend answers any other folder of the build with the editor page, and
  // a collaboration tunnel refuses it: only what Vite puts into dist/assets
  // arrives. Vite puts a file there when a stylesheet names it by a relative
  // address, and copies web/public as it is.
  it('reaches the build as files of dist/assets', () => {
    const styles = sources().filter(path => path.endsWith('.css'));
    const faces = styles.flatMap(path => [...read(path).matchAll(/@font-face\s*{[^}]*}/g)].map(([rule]) => ({ path, rule })));
    expect(faces).toHaveLength(FONT_FILES.length);

    const named = faces.flatMap(({ path, rule }) =>
      [...rule.matchAll(/url\(\s*['"]?([^'")]+)['"]?\s*\)/g)].map(([, address]) => {
        expect(address).toMatch(/^\.\.?\//);
        const file = resolve(web, dirname(path), address);
        expect(statSync(file).isFile()).toBe(true);
        return relative(join(web, 'src'), file).replace(/\\/g, '/');
      }));
    expect(named.sort()).toEqual(FONT_FILES.map(file => `assets/fonts/${file}`).sort());
    const copied = readdirSync(join(web, 'public'), { recursive: true, encoding: 'utf8' });
    expect(copied.filter(path => /\.(?:woff2?|ttf|otf)$/i.test(path))).toEqual([]);
  });

  it('declares every file with its weights and its subset', () => {
    for (const file of FONT_FILES) {
      expect(RESET).toContain(`url('../assets/fonts/${file}') format('woff2')`);
    }
    // The variable fonts cover the weights the editor asks for: 300 to 800 for
    // Inter (reset.css, the panels) and 400 to 500 for JetBrains Mono.
    expect(RESET.match(/font-weight: 300 800;/g)).toHaveLength(2);
    expect(RESET.match(/font-weight: 400 500;/g)).toHaveLength(2);
    expect(RESET.match(/unicode-range:/g)).toHaveLength(4);
    // Until a font is there the system fonts at the end of each stack are used.
    expect(RESET.match(/font-display: swap;/g)).toHaveLength(4);
  });

  it('asks no outside host for a font, in no source file', () => {
    // Spelled in parts, or this file would be a hit of its own search.
    const hosts = new RegExp(`fonts\\.(?:goog${'leapis'}|gst${'atic'})\\.com`);
    const asking = sources().filter(path => hosts.test(read(path)));

    // The tests of the start-up check hold such a line on purpose: it is what
    // that check now refuses.
    expect(asking).toEqual(['src/test/checkBundleSize.test.ts']);
    // Reads every source file: slow on a busy machine that has none cached.
  }, 60_000);

  it('names the families the editor writes in', () => {
    expect(RESET).toContain("font-family: 'Inter'");
    expect(RESET).toContain("font-family: 'JetBrains Mono'");
    expect(read('src/styles/tokens.css')).toContain("--font-mono: 'JetBrains Mono'");
  });
});

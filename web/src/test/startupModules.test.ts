import { readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { grown, startUpFiles } from '../../scripts/startup-modules.mjs';

const src = resolve(__dirname, '..');
const holds = (text: string) => (file: string) => readFileSync(file, 'utf8').includes(text);

// A text only that part holds, so the check does not depend on file names.
const LATE_PARTS = {
  "the MCP app's cloud transport": 'cloud_editor_request',
  'the rows of the Settings panel': 'settings.canvas.gridSizeDescription',
};

describe('start-up modules', () => {
  it.each(Object.entries(LATE_PARTS))('leaves %s out of the start', (_part, text) => {
    expect(startUpFiles().filter(holds(text))).toEqual([]);
    // Without a file that holds it, the line above would pass whatever is loaded.
    const sources = readdirSync(src, { recursive: true, encoding: 'utf8' })
      .filter(file => /\.tsx?$/.test(file) && !/^test[\\/]|\.test\.tsx?$/.test(file));
    expect(sources.map(file => join(src, file)).filter(holds(text))).toHaveLength(1);
  }, 30_000); // parses some 320 files

  it('names what grew or came, largest first, and leaves out what shrank or hardly changed', () => {
    const then = { 'src/a.ts': 1000, 'src/b.ts': 1000, 'src/c.ts': 1000, 'src/gone.ts': 5000 };
    const now = { 'src/a.ts': 1500, 'src/b.ts': 1099, 'src/c.ts': 400, 'src/new.ts': 700 };
    expect(grown(now, then)).toEqual([
      { file: 'src/new.ts', bytes: 700, by: 700, isNew: true },
      { file: 'src/a.ts', bytes: 1500, by: 500, isNew: false },
    ]);
  });
});

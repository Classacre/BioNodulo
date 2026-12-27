import { spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import {
  BUDGET_BYTES, checkBundle, chunkName, externalRequestProblems, LAZY_CHUNKS, lazyChunkProblems, staticImports,
} from '../../scripts/check-bundle-size.mjs';

const dirs: string[] = [];

function dist(files: Record<string, string>, head = ''): string {
  const dir = mkdtempSync(join(tmpdir(), 'bundle-check-'));
  dirs.push(dir);
  mkdirSync(join(dir, 'assets'));
  for (const [name, code] of Object.entries(files)) writeFileSync(join(dir, 'assets', name), code);
  writeFileSync(join(dir, 'index.html'), `<!doctype html><html><head>${head}
    <script type="module" crossorigin src="./assets/index-AAAAAAAA.js"></script>
    <link rel="stylesheet" crossorigin href="./assets/index-CCCCCCCC.css">
  </head><body></body></html>`);
  return dir;
}

// The hints the page carried while the fonts came from Google; they are a problem now.
const fonts = '<link rel="preconnect" href="https://fonts.googleapis.com" /><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />';

afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe('check-bundle-size', () => {
  it('reads static imports only, not dynamic ones', () => {
    const code = 'import{a as b}from"./react-AAAAAAAA.js";import"./side-BBBBBBBB.js";'
      + 'export{c}from"./re-CCCCCCCC.js";const d=()=>import("./App-DDDDDDDD.js");x(()=>import("./zod-EEEEEEEE.js"),[]);';
    expect(staticImports(code).sort()).toEqual(['re-CCCCCCCC.js', 'react-AAAAAAAA.js', 'side-BBBBBBBB.js']);
    expect(chunkName('xyflow-CebN-EtV.js')).toBe('xyflow');
    expect(chunkName('zod-B46s62SX.js')).toBe('zod');
  });

  it('passes a start-up graph that loads zod and clerk on demand only', () => {
    const dir = dist({
      'index-AAAAAAAA.js': 'import{r}from"./react-BBBBBBBB.js";m(()=>import("./App-DDDDDDDD.js"));m(()=>import("./mcp-EEEEEEEE.js"));',
      'react-BBBBBBBB.js': 'export const r=1;',
      'App-DDDDDDDD.js': 'import{r}from"./react-BBBBBBBB.js";m(()=>import("./clerk-FFFFFFFF.js"));',
      'mcp-EEEEEEEE.js': 'import"./zod-GGGGGGGG.js";',
      'zod-GGGGGGGG.js': 'export const z=1;',
      'clerk-FFFFFFFF.js': 'export const c=1;',
      'index-CCCCCCCC.css': 'body{margin:0}',
    });
    const result = checkBundle(dir);
    expect(result.problems).toEqual([]);
    expect(result.graph.map(item => item.file)).toEqual(['App-DDDDDDDD.js', 'index-AAAAAAAA.js', 'react-BBBBBBBB.js']);
  });

  it('fails when the collaboration library is in the start-up graph, and passes when a session loads it', () => {
    const files = (appImport: string) => ({
      'index-AAAAAAAA.js': 'const a=()=>import("./App-DDDDDDDD.js");',
      'App-DDDDDDDD.js': `${appImport};export const app=1;`,
      'CollabLayer-CCCCCCCC.js': 'const y=()=>import("./yjs-YYYYYYYY.js");export default y;',
      'yjs-YYYYYYYY.js': 'export const Doc=1;',
    });
    expect(checkBundle(dist(files('import"./yjs-YYYYYYYY.js"'))).problems.join(' '))
      .toContain('yjs-YYYYYYYY.js is loaded at start-up');
    expect(checkBundle(dist(files('const c=()=>import("./CollabLayer-CCCCCCCC.js")'))).problems).toEqual([]);
  });

  it('fails when zod or clerk is imported statically from the App graph', () => {
    const dir = dist({
      'index-AAAAAAAA.js': 'm(()=>import("./App-DDDDDDDD.js"));',
      'App-DDDDDDDD.js': 'import{h}from"./atoms-HHHHHHHH.js";import"./clerk-FFFFFFFF.js";',
      'atoms-HHHHHHHH.js': 'import{z}from"./zod-GGGGGGGG.js";export const h=1;',
      'zod-GGGGGGGG.js': 'export const z=1;',
      'clerk-FFFFFFFF.js': 'export const c=1;',
    });
    const { problems } = checkBundle(dir);
    expect(problems).toHaveLength(2);
    expect(problems.join('\n')).toContain('zod-GGGGGGGG.js is loaded at start-up');
    expect(problems.join('\n')).toContain('clerk-FFFFFFFF.js is loaded at start-up');
  });

  it('fails when the typo matcher is in the App graph, and passes when the first node search loads it', () => {
    const files = (appImport: string) => ({
      'index-AAAAAAAA.js': 'const a=()=>import("./App-DDDDDDDD.js");',
      'App-DDDDDDDD.js': `${appImport};export const app=1;`,
      'fuse-FFFFFFFF.js': 'export default class{};',
    });
    expect(checkBundle(dist(files('import F from"./fuse-FFFFFFFF.js"'))).problems)
      .toEqual(['fuse-FFFFFFFF.js is loaded at start-up; it must be imported only where it is needed']);
    expect(checkBundle(dist(files('const f=()=>import("./fuse-FFFFFFFF.js")'))).problems).toEqual([]);
  });

  it('wants a chunk outside the start-up graph for every part that loads on first use', () => {
    const graph = ['App-DDDDDDDD.js', 'index-AAAAAAAA.js'];
    const chunks = LAZY_CHUNKS.map(name => `${name}-BBBBBBBB.js`);
    expect(lazyChunkProblems([...graph, ...chunks], graph)).toEqual([]);

    // A stylesheet of that name is no chunk of its code.
    expect(lazyChunkProblems([...graph, ...chunks.slice(1), 'WorkspaceFilePicker-BBBBBBBB.css'], graph))
      .toEqual(['WorkspaceFilePicker has no chunk of its own: something on the start-up path imports it statically']);
    expect(lazyChunkProblems([...graph, ...chunks], [...graph, 'NodeLogsPopover-BBBBBBBB.js']))
      .toEqual(['NodeLogsPopover-BBBBBBBB.js is loaded at start-up; it must be loaded on first use']);
    expect(lazyChunkProblems([...graph, ...chunks.filter(file => !file.startsWith('nodeSearches-'))], graph))
      .toEqual(['nodeSearches has no chunk of its own: something on the start-up path imports it statically']);
    expect(lazyChunkProblems([...graph, ...chunks], [...graph, 'nodeSearches-BBBBBBBB.js']))
      .toEqual(['nodeSearches-BBBBBBBB.js is loaded at start-up; it must be loaded on first use']);
    expect(lazyChunkProblems(graph, graph)).toHaveLength(LAZY_CHUNKS.length);
  });

  it('fails over the budget', () => {
    const dir = dist({
      'index-AAAAAAAA.js': 'm(()=>import("./App-DDDDDDDD.js"));',
      'App-DDDDDDDD.js': `export const big="${'x'.repeat(BUDGET_BYTES)}";`,
    });
    expect(checkBundle(dir).problems.join('\n')).toContain('over the budget');
  });

  it('fails without an App chunk', () => {
    const dir = dist({ 'index-AAAAAAAA.js': 'export const a=1;' });
    expect(checkBundle(dir).problems).toEqual(['no App chunk in dist/assets']);
  });

  it('allows nothing from another origin, the font hosts included', () => {
    expect(externalRequestProblems(`<head>${fonts}</head>`, [])).toHaveLength(2);
    expect(externalRequestProblems('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">', [])).toHaveLength(1);
    expect(externalRequestProblems('<link rel="preconnect" href="https://cdn.example.com">', [])).toHaveLength(1);
    expect(externalRequestProblems('<script src="//cdn.example.com/x.js"></script>', [])).toHaveLength(1);
    expect(externalRequestProblems('<script type="module" src="./assets/index-AAAAAAAA.js"></script>', [])).toEqual([]);
    // The fonts the app serves itself.
    expect(externalRequestProblems('', [['index.css', "@font-face{src:url(./inter-latin-AAAAAAAA.woff2) format('woff2')}"]])).toEqual([]);
    expect(externalRequestProblems('', [['index.css', "@import url('https://fonts.googleapis.com/css2?family=Inter');body{}"]]))
      .toEqual(['index.css imports https://fonts.googleapis.com/css2?family=Inter']);
  });

  it('checks the build, and fails on it, when it is started through a linked folder', () => {
    const web = mkdtempSync(join(tmpdir(), 'bundle-check-'));
    dirs.push(web);
    cpSync(resolve(__dirname, '../../scripts'), join(web, 'scripts'), { recursive: true });
    cpSync(dist({
      'index-AAAAAAAA.js': 'm(()=>import("./App-DDDDDDDD.js"));',
      'App-DDDDDDDD.js': 'import"./zod-EEEEEEEE.js";',
      'zod-EEEEEEEE.js': 'export const z=1;',
    }), join(web, 'dist'), { recursive: true });
    const link = join(web, 'linked');
    // A junction needs no special right on Windows; elsewhere the type is ignored.
    symlinkSync(join(web, 'scripts'), link, 'junction');
    try {
      const { status, stdout, stderr } = spawnSync(process.execPath, [join(link, 'check-bundle-size.mjs')], { encoding: 'utf8' });
      expect(stdout).toContain('Start-up JavaScript:');
      // The copy has neither packages nor sources to list; the total stays the last line.
      const lines = stdout.trimEnd().split('\n');
      expect(lines.filter(line => line.startsWith('No list of start-up modules: '))).toHaveLength(1);
      expect(lines.at(-1)).toMatch(/^Start-up JavaScript:/);
      expect(stderr).toContain('FAIL zod-EEEEEEEE.js is loaded at start-up');
      expect(status).toBe(1);
    } finally {
      unlinkSync(link);
    }
  });
});

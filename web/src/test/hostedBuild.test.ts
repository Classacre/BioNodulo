import { readdirSync, readFileSync } from 'node:fs';
import { join, relative, resolve, sep } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { hostedEditorApiBase, isHostedEditorBuild } from '../hostedBuild';

afterEach(() => vi.unstubAllEnvs());

describe('what a build knows about its deployment', () => {
  it.each([
    ['/api/editor/', '/api/editor', true],
    ['https://editor.example.test//', 'https://editor.example.test', true],
    ['', '', false],
    [undefined, '', false],
  ])('reads the address %j as %j', (given, base, hosted) => {
    vi.stubEnv('VITE_EDITOR_API_BASE', given);
    expect(hostedEditorApiBase()).toBe(base);
    expect(isHostedEditorBuild()).toBe(hosted);
  });

  it('is asked by every other module, none of which reads the variable itself', () => {
    const src = resolve(__dirname, '..');
    const readers = readdirSync(src, { recursive: true, withFileTypes: true })
      .filter(entry => entry.isFile() && /\.tsx?$/.test(entry.name))
      .map(entry => join(entry.parentPath, entry.name))
      .filter(file => !file.startsWith(join(src, 'test') + sep))
      .filter(file => /import\.meta\.env\??\.VITE_EDITOR_API_BASE/.test(readFileSync(file, 'utf8')))
      .map(file => relative(src, file));
    expect(readers).toEqual(['hostedBuild.ts']);
    // Reads every source file: slow on a busy machine that has none cached.
  }, 60_000);
});

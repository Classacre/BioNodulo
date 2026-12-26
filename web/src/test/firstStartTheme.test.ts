// Which theme the editor starts in, and what the desktop app learns of it for
// its own first pages: without a saved choice the system's light or dark
// setting decides, a saved choice always wins.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const KEY = 'bionodulo.palette';
const root = document.documentElement;
/** The script the desktop shell runs in the editor's page (main_window.rs). */
const shellScript = readFileSync(resolve(__dirname, '../../../desktop/src-tauri/src/editor_theme.js'), 'utf8');
const askedByTheShell = () => (0, eval)(shellScript) as string | null;

/** Load the editor's palettes as a fresh page on a light or dark system does. */
async function start(system: 'light' | 'dark', saved?: string) {
  if (saved) localStorage.setItem(KEY, saved);
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === `(prefers-color-scheme: ${system})` }));
  vi.resetModules();
  return import('../state/palettes');
}

beforeEach(() => {
  localStorage.clear();
  root.removeAttribute('class');
  delete root.dataset.palette;
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  document.getElementById('bn-boot')?.remove();
});

describe('the theme of the first start', () => {
  it.each(['light', 'dark'] as const)('is the plain %s theme on a %s system', async system => {
    const palettes = await start(system);
    // Fluorescence or any other theme is only ever chosen by a person.
    expect(palettes.getActivePaletteId()).toBe(system);
    expect(root.dataset.palette).toBe(system);
    expect(root.classList.contains('dark')).toBe(system === 'dark');
    expect(localStorage.getItem(KEY)).toBeNull();
    expect(askedByTheShell()).toBe('system');
  });

  it('is the saved one on either system, whichever it is', async () => {
    const { BUILT_IN_PALETTES } = await start('light');
    for (const { id, mode } of BUILT_IN_PALETTES) {
      for (const system of ['light', 'dark'] as const) {
        const palettes = await start(system, id);
        expect(palettes.getActivePaletteId(), `${id} on a ${system} system`).toBe(id);
        expect(root.dataset.palette).toBe(id);
        expect(root.classList.contains('dark')).toBe(mode === 'dark');
        expect(askedByTheShell()).toBe(mode);
      }
    }
  });

  it('is told to the desktop shell again after another one is picked', async () => {
    const palettes = await start('light');
    palettes.setActivePaletteId('dark');
    palettes.applyPalette('dark');
    expect(askedByTheShell()).toBe('dark');
  });
});

describe('what the desktop shell learns while the editor starts', () => {
  it('is nothing before a theme is applied or while the start screen is up', async () => {
    expect(askedByTheShell()).toBeNull();
    await start('light', 'dark');
    const boot = document.createElement('div');
    boot.id = 'bn-boot';
    document.body.appendChild(boot);
    expect(askedByTheShell()).toBeNull();
    boot.remove();
    expect(askedByTheShell()).toBe('dark');
  });

  it('names the start screen by the id it has in index.html', () => {
    expect(readFileSync(resolve(__dirname, '../../index.html'), 'utf8')).toContain('id="bn-boot"');
  });
});

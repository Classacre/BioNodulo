import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, it, expect, afterEach } from 'vitest';
import {
  ALL_PALETTE_TOKENS,
  applyPalette,
  completePalette,
  customPaletteId,
  BUILT_IN_PALETTES,
  getResolvedPaletteMode,
  paletteThemeMode,
  removeCustomPalette,
  upsertCustomPalette,
} from '../state/palettes';
import type { ThemePalette } from '../state/palettes';
import { contrastRatio } from '../utils/typeColors';

describe('palettes.completePalette', () => {
  it('fills missing tokens from the built-in palette of each mode', () => {
    const partial: ThemePalette = {
      id: 'partial',
      name: 'Partial',
      description: 'sparse',
      preview: ['#000'],
      light: { accent: '#abc123' },
      dark: { canvas: '#0a0a0a' },
    };
    const completed = completePalette(partial);
    expect(completed.light.accent).toBe('#abc123');
    expect(completed.dark.canvas).toBe('#0a0a0a');
    // Tokens NOT specified come from Light in light mode and Dark in dark mode.
    const light = BUILT_IN_PALETTES.find(palette => palette.id === 'light')!;
    const dark = BUILT_IN_PALETTES.find(palette => palette.id === 'dark')!;
    expect(completed.light.canvas).toBe(light.light.canvas);
    expect(completed.dark.accent).toBe(dark.dark.accent);
  });

  it('returns the input unchanged when there is no base palette', () => {
    const palette: ThemePalette = {
      id: 'x', name: 'X', description: '', preview: [], light: {}, dark: {},
    };
    const completed = completePalette(palette);
    expect(completed.id).toBe('x');
  });
});

describe('palettes.getResolvedPaletteMode', () => {
  it('returns the explicit mode when provided', () => {
    expect(getResolvedPaletteMode('dark')).toBe('dark');
    expect(getResolvedPaletteMode('light')).toBe('light');
  });

  it('falls back to light when document.documentElement has no dark marker', () => {
    document.documentElement.classList.remove('dark');
    document.documentElement.removeAttribute('data-theme');
    expect(getResolvedPaletteMode()).toBe('light');
  });

  it('reads dark from data-theme', () => {
    document.documentElement.setAttribute('data-theme', 'dark');
    expect(getResolvedPaletteMode()).toBe('dark');
    document.documentElement.removeAttribute('data-theme');
  });
});

describe('palette theme modes', () => {
  it('exposes light and dark as selectable palettes with explicit modes', () => {
    expect(BUILT_IN_PALETTES.map(palette => palette.id)).toEqual(expect.arrayContaining(['light', 'dark']));
    expect(paletteThemeMode('light')).toBe('light');
    expect(paletteThemeMode('dark')).toBe('dark');
    // Every palette is now self-describing — light/dark are not special. A
    // themed palette reports its own mode rather than `null`.
    expect(paletteThemeMode('bionodulo')).toBe('light');
    for (const palette of BUILT_IN_PALETTES) {
      expect(palette.mode === 'light' || palette.mode === 'dark', `${palette.id} mode`).toBe(true);
    }
  });
});

describe('palettes.applyPalette', () => {
  afterEach(() => {
    document.documentElement.className = '';
    document.documentElement.removeAttribute('data-theme');
    document.documentElement.removeAttribute('data-palette');
  });

  it("drives the .dark class and canvas token from each palette's own mode", () => {
    const root = document.documentElement;

    applyPalette('dark');
    expect(root.classList.contains('dark')).toBe(true);
    expect(root.dataset.theme).toBe('dark');
    expect(root.dataset.palette).toBe('dark');
    const darkCanvas = root.style.getPropertyValue('--canvas');

    // Switching from dark to a themed (light-mode) palette must fully switch:
    // the .dark class clears and the tokens become the themed palette's own —
    // this reproduces the bug where dark -> other palette did not change.
    applyPalette('clinical');
    expect(root.dataset.palette).toBe('clinical');
    expect(root.classList.contains('dark')).toBe(false);
    expect(root.dataset.theme).toBe('light');
    expect(root.style.getPropertyValue('--canvas')).not.toBe(darkCanvas);

    // And back to a dark palette re-applies the dark class.
    applyPalette('dark');
    expect(root.classList.contains('dark')).toBe(true);
  });
});

describe('a copy of a built-in palette', () => {
  const original = BUILT_IN_PALETTES.find(palette => palette.id === 'fluorescence')!;
  const copy: ThemePalette = { ...original, id: 'my-fluorescence', name: 'My Fluorescence', base: 'fluorescence' };
  const applied = (id: string) => {
    applyPalette(id);
    return { palette: document.documentElement.dataset.palette, style: document.documentElement.getAttribute('style') };
  };

  afterEach(() => {
    removeCustomPalette(copy.id);
    applyPalette('light');
  });

  it('is drawn as its original: the same colours and the same rules of its own', () => {
    upsertCustomPalette(copy);
    expect(applied(copy.id)).toEqual(applied('fluorescence'));
  });

  it('that names no original keeps its own id', () => {
    upsertCustomPalette({ ...copy, base: undefined });
    expect(applied(copy.id).palette).toBe('my-fluorescence');
  });
});

describe('the danger fill of a palette', () => {
  const tokensOf = (light: ThemePalette['light']) => completePalette({ id: 'own', name: 'Own', description: '', preview: [], light, dark: {} }).light;

  it('takes the text that reads on it, and moves away from that text under the pointer', () => {
    expect(tokensOf({ danger: '#b91c1c' })).toMatchObject({ 'danger-contrast': '#ffffff', 'danger-hover': 'color-mix(in srgb, #b91c1c 88%, black)' });
    expect(tokensOf({ danger: '#ffb4a8' })).toMatchObject({ 'danger-contrast': '#020617', 'danger-hover': 'color-mix(in srgb, #ffb4a8 88%, white)' });
  });

  it('keeps what a palette author sets', () => {
    expect(tokensOf({ danger: '#b91c1c', 'danger-contrast': '#000000', 'danger-text': '#7f1d1d' }))
      .toMatchObject({ 'danger-contrast': '#000000', 'danger-hover': 'color-mix(in srgb, #b91c1c 88%, white)', 'danger-text': '#7f1d1d' });
  });
});

describe('design token documentation', () => {
  it('documents every CSS token and built-in canvas pattern', () => {
    const docs = readFileSync(resolve(process.cwd(), '..', 'docs/DESIGN_TOKENS.md'), 'utf8');

    for (const token of ALL_PALETTE_TOKENS) {
      expect(docs, `missing --${token}`).toContain(`--${token}`);
    }

    for (const palette of BUILT_IN_PALETTES) {
      const expectedRow = `| ${palette.name} (\`${palette.id}\`) | \`${palette.canvasPattern ?? 'none'}\` |`;
      expect(docs, `missing pattern row for ${palette.id}`).toContain(expectedRow);
    }
  });
});

describe('the id of a theme made in Settings', () => {
  it('comes from the typed name, else from a fixed word, never from the default name of the language', () => {
    expect(customPaletteId('  Night Lab ')).toBe('custom-night-lab');
    expect(customPaletteId('')).toBe('custom-custom-theme');
    expect(customPaletteId('   ')).toBe('custom-custom-theme');
    // A name with no latin letter or digit still gets an id of its own.
    expect(customPaletteId('Тема', 1234)).toBe('custom-1234');
  });
});

describe('text on the accent fill', () => {
  it('reaches 4.5:1 in every built-in palette, and the hover fill moves away from the text', () => {
    for (const palette of BUILT_IN_PALETTES) {
      const mode = palette.mode ?? 'light';
      const tokens = completePalette(palette)[mode];
      const ratio = contrastRatio(tokens['accent-contrast'], tokens.accent);
      expect(ratio, `${palette.id}: ${tokens['accent-contrast']} on ${tokens.accent}`).toBeGreaterThanOrEqual(4.5);
      const away = tokens['accent-contrast'] === '#ffffff' ? 'black' : 'white';
      expect(tokens['accent-hover']).toBe(`color-mix(in srgb, ${tokens.accent} 88%, ${away})`);
    }
  });

  it('keeps a palette author\'s own accent text', () => {
    const own = completePalette({ id: 'own', name: 'Own', description: '', preview: [], light: { accent: '#0d9488', 'accent-contrast': '#ffffff' }, dark: {} });
    expect(own.light['accent-contrast']).toBe('#ffffff');
  });
});

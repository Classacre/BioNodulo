// What an element inside the page reads for each palette token, with the
// real stylesheet loaded: the palette sets its tokens on the root element,
// and body (which carries the class dark in a dark palette) and React Flow's
// wrapper (which carries it too) must inherit them, not the defaults.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import {
  ALL_PALETTE_TOKENS, applyPalette, BUILT_IN_PALETTES, clearPaletteOverrides, completePalette,
  getActivePaletteId, removeCustomPalette, upsertCustomPalette, type ThemePalette,
} from '../state/palettes';
import { contrastRatio, parseColor } from '../utils/typeColors';

const tokensCss = readFileSync(resolve(__dirname, '../styles/tokens.css'), 'utf8');

// A dark theme as the theme maker in Settings saves it: the nine colours it
// asks for, the rest derived.
const MAKER_DARK: ThemePalette = {
  id: 'custom-night-probe',
  name: 'Night probe',
  description: '',
  preview: ['#1d4ed8', '#111111', '#1a1a1a'],
  mode: 'dark',
  light: {},
  dark: {
    canvas: '#111111', surface: '#1a1a1a', text: '#eeeeee', accent: '#1d4ed8', border: '#3a3a3a',
    danger: '#f87171', warning: '#fbbf24', success: '#4ade80', info: '#60a5fa',
  },
};

const PALETTE_IDS = [...BUILT_IN_PALETTES.map(palette => palette.id), MAKER_DARK.id];

/** A colour token as the browser would resolve it: hex, rgb() or one color-mix(in srgb, a p%, b). */
function resolveColor(value: string): [number, number, number] {
  const text = value.trim();
  const mixed = /^color-mix\(in srgb,\s*(.+?)\s+(\d+(?:\.\d+)?)%,\s*(.+)\)$/.exec(text);
  if (mixed) {
    const share = Number(mixed[2]) / 100;
    const a = resolveColor(mixed[1]);
    const b = resolveColor(mixed[3]);
    return a.map((channel, i) => channel * share + b[i] * (1 - share)) as [number, number, number];
  }
  const rgb = parseColor(text);
  if (!rgb) throw new Error(`cannot read colour ${text}`);
  return rgb;
}
const hex = (value: string) => `#${resolveColor(value).map(c => Math.round(c).toString(16).padStart(2, '0')).join('')}`;
const contrast = (a: string, b: string) => contrastRatio(hex(a), hex(b));
const same = (value: string) => value.replace(/\s+/g, '');

let style: HTMLStyleElement;
let inBody: HTMLElement;
let flowWrapper: HTMLElement;
let inFlow: HTMLElement;
const startPalette = getActivePaletteId();

beforeAll(() => {
  style = document.createElement('style');
  style.textContent = tokensCss;
  document.head.appendChild(style);
  upsertCustomPalette(MAKER_DARK);
});

afterAll(() => {
  removeCustomPalette(MAKER_DARK.id);
  style.remove();
  clearPaletteOverrides();
  applyPalette(startPalette);
});

afterEach(() => {
  inBody?.remove();
  flowWrapper?.remove();
});

function mount() {
  inBody = document.createElement('div');
  document.body.appendChild(inBody);
  // React Flow puts the class dark on its wrapper in a dark palette.
  flowWrapper = document.createElement('div');
  flowWrapper.className = document.documentElement.classList.contains('dark') ? 'react-flow dark' : 'react-flow';
  inFlow = document.createElement('div');
  flowWrapper.appendChild(inFlow);
  document.body.appendChild(flowWrapper);
}

const seen = (element: Element, token: string) => getComputedStyle(element).getPropertyValue(`--${token}`).trim();

describe('the palette tokens inside the page', () => {
  it.each(PALETTE_IDS)('are the palette\'s own for %s, in body and on the canvas', id => {
    const raw = applyPalette(id)!;
    mount();
    const mode = raw.mode ?? 'light';
    expect(document.body.classList.contains('dark')).toBe(mode === 'dark');
    const tokens = completePalette(raw)[mode];
    const differs: Record<string, { palette: string; body: string; canvas: string }> = {};
    for (const token of ALL_PALETTE_TOKENS) {
      const body = seen(inBody, token);
      const canvas = seen(inFlow, token);
      if (same(body) !== same(tokens[token]) || same(canvas) !== same(tokens[token])) {
        differs[token] = { palette: tokens[token], body, canvas };
      }
    }
    expect(differs).toEqual({});
  });

  it('shows High contrast and Dark differently', () => {
    applyPalette('dark');
    mount();
    const dark = Object.fromEntries(['canvas', 'surface', 'text', 'border', 'accent'].map(t => [t, seen(inBody, t)]));
    inBody.remove();
    applyPalette('contrast');
    mount();
    const contrastPalette = Object.fromEntries(['canvas', 'surface', 'text', 'border', 'accent'].map(t => [t, seen(inBody, t)]));
    expect(contrastPalette).toEqual({ canvas: '#000000', surface: '#0a0a0a', text: '#ffffff', border: '#ffffff', accent: '#facc15' });
    for (const token of Object.keys(dark)) expect(contrastPalette[token], token).not.toBe(dark[token]);
  });

  it.each(PALETTE_IDS)('gives the primary label 4.5:1 on the fill that is drawn, for %s', id => {
    applyPalette(id);
    mount();
    const label = seen(inBody, 'accent-contrast');
    expect(contrast(label, seen(inBody, 'accent')), `${label} on ${seen(inBody, 'accent')}`).toBeGreaterThanOrEqual(4.5);
    expect(contrast(label, seen(inBody, 'accent-hover'))).toBeGreaterThanOrEqual(4.5);
  });

  it('derives readable panels and accent tints for a theme made dark in Settings', () => {
    const tokens = completePalette(MAKER_DARK).dark;
    // The steps of its own surface, not the light fallback's near-white panels.
    expect(contrast(tokens.text, tokens['surface-2'])).toBeGreaterThanOrEqual(4.5);
    expect(contrast(tokens.text, tokens['surface-3'])).toBeGreaterThanOrEqual(4.5);
    expect(resolveColor(tokens['surface-2'])[0]).toBeGreaterThan(resolveColor(tokens.surface)[0]);
    // A selected rail button: accent-dark text on the accent-light tint.
    expect(contrast(tokens['accent-dark'], tokens['accent-light'])).toBeGreaterThanOrEqual(4.5);
    expect(contrast(tokens.text, tokens['accent-light'])).toBeGreaterThanOrEqual(4.5);
  });

  it('fills what a dark palette leaves out from the built-in Dark palette', () => {
    const tokens = completePalette({ id: 'sparse', name: 'Sparse', description: '', preview: [], mode: 'dark', light: {}, dark: { accent: '#facc15' } }).dark;
    const dark = BUILT_IN_PALETTES.find(palette => palette.id === 'dark')!.dark;
    expect(tokens.canvas).toBe(dark.canvas);
    expect(tokens.surface).toBe(dark.surface);
    expect(tokens['surface-2']).toBe(dark['surface-2']);
    expect(tokens.text).toBe(dark.text);
  });
});

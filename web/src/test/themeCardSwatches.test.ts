// The colour swatches on the theme cards in Settings > Appearance show on every
// card, dark ones included: each has an opaque outline made from the current
// theme's own colours. The swatch's colour is an inline background that reaches
// under its border, so a see-through outline would be mixed over the swatch and
// not over the card, and a black swatch on a near-black card would have no edge.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import postcss from 'postcss';
import { describe, expect, it } from 'vitest';
import { BUILT_IN_PALETTES, completePalette, type ThemePalette } from '../state/palettes';
import { contrastRatio, parseColor } from '../utils/typeColors';

const panelsCss = readFileSync(resolve(__dirname, '../styles/panels.css'), 'utf8');

// A dark theme as the theme maker in Settings saves it (the same one paletteCascade.test.ts uses).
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

type Rgb = [number, number, number];
/** A colour token as the browser would resolve it: hex, rgb() or one color-mix(in srgb, a p%, b). */
function resolveColor(value: string): Rgb {
  const text = value.trim();
  const mixed = /^color-mix\(in srgb,\s*(.+?)\s+(\d+(?:\.\d+)?)%,\s*(.+)\)$/.exec(text);
  if (mixed) {
    const share = Number(mixed[2]) / 100;
    const a = resolveColor(mixed[1]);
    const b = resolveColor(mixed[3]);
    return a.map((channel, i) => channel * share + b[i] * (1 - share)) as Rgb;
  }
  const rgb = parseColor(text);
  if (!rgb) throw new Error(`cannot read colour ${text}`);
  return rgb;
}
const hex = (rgb: Rgb) => `#${rgb.map(c => Math.round(c).toString(16).padStart(2, '0')).join('')}`;
const contrast = (a: Rgb, b: Rgb) => contrastRatio(hex(a), hex(b));

/** The token set the page really gets: only the set of the palette's own mode is ever applied. */
const APPLIED = [...BUILT_IN_PALETTES, MAKER_DARK].map(raw => {
  const mode = raw.mode ?? 'light';
  return { id: raw.id, tokens: completePalette(raw)[mode] };
});

function swatchBorder(): string {
  let border = '';
  postcss.parse(panelsCss).walkRules('.palette-swatches i', rule => {
    rule.walkDecls('border', decl => { border = decl.value.replace(/\s+/g, ' '); });
  });
  return border;
}

describe('the outline of a theme card swatch', () => {
  it('is one pixel in the text colour, 35 % of it over the card', () => {
    expect(swatchBorder()).toBe('1px solid color-mix(in srgb, var(--text) 35%, var(--surface-2))');
  });

  it('is opaque: no rgba() colour', () => {
    expect(swatchBorder()).not.toContain('rgba(');
  });

  it.each(APPLIED)('reads at 1.5:1 against the card in the $id theme', ({ tokens }) => {
    const card = resolveColor(tokens['surface-2']);
    const outline = resolveColor(`color-mix(in srgb, ${tokens.text} 35%, ${tokens['surface-2']})`);
    expect(contrast(outline, card)).toBeGreaterThanOrEqual(1.5);
  });

  it('reads against both the dark card and each swatch the look found lost on it', () => {
    // The swatches the live look found lost on a dark card: they sit within 1.5:1 of it.
    const lost: Rgb[] = [[28, 25, 23], [15, 23, 42], [0, 0, 0]];
    const dark = APPLIED.find(set => set.id === 'dark')!;
    const card = resolveColor(dark.tokens['surface-2']);
    for (const swatch of lost) {
      const outline = resolveColor(`color-mix(in srgb, ${dark.tokens.text} 35%, ${dark.tokens['surface-2']})`);
      expect(contrast(outline, card)).toBeGreaterThanOrEqual(1.5);
      expect(contrast(outline, swatch)).toBeGreaterThanOrEqual(1.5);
    }
  });
});

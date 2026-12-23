// The names and marks of the rows in a workflow's picture can be told from the
// node they are drawn on in every palette a person can apply.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import postcss from 'postcss';
import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { BUILT_IN_PALETTES, completePalette, type ThemePalette } from '../state/palettes';
import type { Workflow } from '../types';
import { contrastRatio, parseColor } from '../utils/typeColors';
import { workflowPicture } from '../utils/workflowPicture';
import { DEFAULT_THEME, type ThumbnailTheme } from '../utils/workflowThumbnail';

const { input_file, sbol_design_import } = normalizeObjectInfo(rawMetadata);
const workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Contrast',
  nodes: [
    { id: 'a', type: 'input_file', position: [0, 0], params: {} },
    { id: 'b', type: 'sbol_design_import', position: [300, 0], params: {} },
  ],
  edges: [],
} as unknown as Workflow;

// --muted is not a palette token: it belongs to the light and the dark mode.
const tokens = postcss.parse(readFileSync(resolve(__dirname, '../styles/tokens.css'), 'utf8'));
function mutedOf(selector: string): string {
  let value = '';
  tokens.walkRules(rule => {
    if (rule.selectors.includes(selector)) rule.walkDecls('--muted', decl => { value ||= decl.value; });
  });
  return value;
}
const MUTED = { light: mutedOf(':root'), dark: mutedOf(':root.dark') };

// A dark theme as the theme maker in Settings saves it (the same one paletteCascade.test.ts uses).
const MAKER_DARK: ThemePalette = {
  id: 'custom-night-probe', name: 'Night probe', description: '', preview: ['#1d4ed8', '#111111', '#1a1a1a'], mode: 'dark', light: {},
  dark: {
    canvas: '#111111', surface: '#1a1a1a', text: '#eeeeee', accent: '#1d4ed8', border: '#3a3a3a',
    danger: '#f87171', warning: '#fbbf24', success: '#4ade80', info: '#60a5fa',
  },
};

const THEMES: [string, ThumbnailTheme][] = [
  ...[...BUILT_IN_PALETTES, MAKER_DARK].map((raw): [string, ThumbnailTheme] => {
    const mode = raw.mode ?? 'light';
    const { canvas, surface, text, border } = completePalette(raw)[mode];
    return [raw.id, { canvas, surface, text, border, muted: MUTED[mode] }];
  }),
  ['the cards', DEFAULT_THEME],
];

/** A colour with alpha (rgba()) as it looks over an opaque one. */
function opaque(color: string, under: string): string {
  const alpha = Number(/^rgba\([^)]*,\s*([\d.]+)\)$/.exec(color)?.[1] ?? 1);
  const [top, below] = [parseColor(color)!, parseColor(under)!];
  return `rgb(${top.map((channel, i) => channel * alpha + below[i] * (1 - alpha)).join(',')})`;
}

function rows(theme: ThumbnailTheme, quality: number) {
  const url = workflowPicture(workflow, { objectInfo: { input_file, sbol_design_import }, theme, quality });
  const svg = new DOMParser().parseFromString(decodeURIComponent(url.slice(url.indexOf(',') + 1)), 'image/svg+xml');
  return {
    fills: [...svg.querySelectorAll('g.node-rows')].map(group => group.getAttribute('fill')!),
    texts: svg.querySelectorAll('g.node-rows text').length,
    marks: svg.querySelectorAll('g.node-rows :is(circle, rect)').length,
  };
}

const LIGHT = THEMES[0][1];

describe('the rows of a picture against the node they are on', () => {
  it('knows the muted colour of both modes', () => {
    expect(parseColor(MUTED.light)).not.toBeNull();
    expect(parseColor(MUTED.dark)).not.toBeNull();
    expect(MUTED.light).not.toBe(MUTED.dark);
  });

  it.each(THEMES)('read in %s', (_, theme) => {
    const surface = opaque(theme.surface, theme.canvas);
    const names = rows(theme, 1);
    expect(names.texts).toBeGreaterThan(0);
    for (const fill of names.fills) expect(contrastRatio(fill, surface)).toBeGreaterThanOrEqual(4.5);
    const marks = rows(theme, 0.25);
    expect(marks.texts).toBe(0);
    expect(marks.marks).toBeGreaterThan(0);
    for (const fill of marks.fills) expect(contrastRatio(fill, surface)).toBeGreaterThanOrEqual(3);
  });

  it('take the text colour on a surface the muted colour does not stand out from', () => {
    const { fills, texts } = rows({ ...LIGHT, surface: '#9ca3af', text: '#111827' }, 1);
    expect(texts).toBeGreaterThan(0);
    expect(new Set(fills)).toEqual(new Set(['#111827']));
  });

  it('are marks where only those stand out, and nothing where neither does', () => {
    // 3.7 : 1 on white is enough for a dot, not for a name.
    const faint = rows({ ...LIGHT, surface: '#ffffff', text: '#808080', muted: '#cccccc' }, 1);
    expect([faint.texts, new Set(faint.fills)]).toEqual([0, new Set(['#808080'])]);
    expect(faint.marks).toBeGreaterThan(0);
    expect(rows({ ...LIGHT, surface: '#ffffff', text: '#dddddd', muted: '#cccccc' }, 1).fills).toEqual([]);
  });

  it('judge a see-through surface over the canvas, and draw nothing on one they cannot read', () => {
    // White at a tenth over a dark canvas is dark: the light mode's muted grey does not read on it.
    const glass = { ...LIGHT, canvas: '#0f172a', surface: 'rgba(255,255,255,0.1)', text: '#ffffff' };
    expect(new Set(rows(glass, 1).fills)).toEqual(new Set(['#ffffff']));
    expect(rows({ ...LIGHT, surface: '#ffffff1a', canvas: '#0f172a', text: '#ffffff' }, 1).fills).toEqual(['#ffffff', '#ffffff']);
    for (const surface of ['var(--nope)', 'color-mix(in srgb, red 20%, blue)', '']) {
      expect(rows({ ...LIGHT, surface }, 1).fills).toEqual([]);
    }
  });
});

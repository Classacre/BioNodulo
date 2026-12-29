// A dialog shows its edge on the dimmed page in every palette a person can
// apply, and every control shows one focus mark in the accent colour. The
// stylesheets are read as text (the test environment does not lay them out);
// the drawn edge and rings are measured in the browser spec cp-104-polish.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import postcss, { type Rule } from 'postcss';
import { afterEach, describe, expect, it } from 'vitest';
import { specificity } from '../../scripts/css-diff.mjs';
import {
  applyPalette, BUILT_IN_PALETTES, clearPaletteOverrides, completePalette, getActivePaletteId, removeCustomPalette,
  upsertCustomPalette, type ThemePalette,
} from '../state/palettes';
import { contrastRatio, parseColor } from '../utils/typeColors';

const STYLES = resolve(__dirname, '../styles');
const readStyle = (name: string) => readFileSync(join(STYLES, name), 'utf8');

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap(name => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) return cssFiles(full);
    return name.endsWith('.css') ? [full] : [];
  });
}

const squash = (text: string) => text.replace(/\s+/g, ' ').replace(/"/g, "'").trim();

/** The rules of `css` with exactly this selector (quotes and spacing aside), outside any at-rule. */
function rulesFor(css: string, selector: string): Rule[] {
  const found: Rule[] = [];
  postcss.parse(css).walkRules(rule => {
    if (rule.parent?.type === 'root' && squash(rule.selector) === squash(selector)) found.push(rule);
  });
  return found;
}
const declarations = (rule: Rule) => Object.fromEntries(
  rule.nodes.flatMap(node => (node.type === 'decl' ? [[node.prop, squash(node.value)]] : [])),
);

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
// The overlay under a dialog is black at 40 % (.modal-overlay in modals.css).
const dimmed = (rgb: Rgb) => rgb.map(c => c * 0.6) as Rgb;

/** The token set the page really gets: only the set of the palette's own mode is ever applied. */
const APPLIED = [...BUILT_IN_PALETTES, MAKER_DARK].map(raw => {
  const mode = raw.mode ?? 'light';
  return { id: raw.id, mode, builtIn: raw !== MAKER_DARK, tokens: completePalette(raw)[mode] };
});

function needsEdge(tokens: Record<string, string>): boolean {
  const surface = resolveColor(tokens.surface);
  return contrast(surface, dimmed(resolveColor(tokens.canvas))) < 1.5 || contrast(surface, dimmed(surface)) < 1.5;
}

describe('the edge of a dialog on the dimmed page', () => {
  const modalsCss = readStyle('modals.css');

  it('is a border in the palette\'s border colour whenever the palette is dark', () => {
    const [rule] = rulesFor(modalsCss, '.dark .modal-content');
    expect(rule, 'no rule .dark .modal-content in modals.css').toBeDefined();
    expect(declarations(rule).border).toBe('1px solid var(--border)');
  });

  it('is needed by every applied dark set and by no applied light set', () => {
    const verdict = Object.fromEntries(APPLIED.map(set => [set.id, needsEdge(set.tokens)]));
    // The light sets keep the shadow alone; a dark one that the class dark carries gets the border.
    const wrong = APPLIED.filter(set => verdict[set.id] && set.mode !== 'dark').map(set => set.id);
    expect(wrong, 'an applied light palette has a dialog without an edge').toEqual([]);
    expect(verdict).toEqual({
      light: false, dark: true, fluorescence: true, bionodulo: false, clinical: false, field: false, contrast: true, [MAKER_DARK.id]: true,
    });
  });

  it('shows: the border reads at 1.5:1 on the dimmed page in every set that needs it', () => {
    for (const set of APPLIED.filter(item => needsEdge(item.tokens))) {
      const ratio = contrast(resolveColor(set.tokens.border), dimmed(resolveColor(set.tokens.canvas)));
      expect(ratio, `${set.id}: border ${set.tokens.border} on the dimmed canvas`).toBeGreaterThanOrEqual(1.5);
    }
  });

  // Dark colours saved as a light theme: the class dark is not set for it.
  const DARK_AS_LIGHT: ThemePalette = {
    ...MAKER_DARK, id: 'custom-dark-as-light', mode: 'light', light: MAKER_DARK.dark, dark: {},
  };
  const startPalette = getActivePaletteId();
  afterEach(() => {
    removeCustomPalette(MAKER_DARK.id);
    removeCustomPalette(DARK_AS_LIGHT.id);
    applyPalette(startPalette);
  });

  it('follows the surface colour, whatever mode the palette was saved with', () => {
    const [rule] = rulesFor(modalsCss, '[data-dark-surface] .modal-content');
    expect(rule, 'no rule [data-dark-surface] .modal-content in modals.css').toBeDefined();
    expect(declarations(rule).border).toBe('1px solid var(--border)');

    upsertCustomPalette(MAKER_DARK);
    upsertCustomPalette(DARK_AS_LIGHT);
    const root = document.documentElement;
    for (const { id, mode } of APPLIED) {
      applyPalette(id);
      expect(root.hasAttribute('data-dark-surface'), id).toBe(mode === 'dark');
    }
    applyPalette(DARK_AS_LIGHT.id);
    expect(root.hasAttribute('data-dark-surface')).toBe(true);
    expect(root.classList.contains('dark')).toBe(false);
    clearPaletteOverrides();
    expect(root.hasAttribute('data-dark-surface')).toBe(false);
  });
});

const BASE_FOCUS = ":where(button, a[href], input, select, textarea, summary, [tabindex='0']):where(:focus-visible)";
const FIELD_FOCUS = ":where(input:not([type]), input[type='text'], input[type='password'], input[type='search'], input[type='number'], input[type='date'], select, textarea):where(:focus-visible)";

/** The selector's top-level parts, split at the brackets' outer level. */
function topLevelGroups(selector: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let current = '';
  for (const char of selector.trim()) {
    current += char;
    if (char === '(') depth += 1;
    if (char === ')') {
      depth -= 1;
      if (depth === 0) { parts.push(current.trim()); current = ''; }
    }
  }
  if (current.trim()) parts.push(current.trim());
  return parts;
}

describe('one focus mark for every control', () => {
  const controlsCss = readStyle('controls.css');

  it('draws the accent ring from one base rule', () => {
    const [rule] = rulesFor(controlsCss, BASE_FOCUS);
    expect(rule, 'no base focus rule in controls.css').toBeDefined();
    expect(declarations(rule)).toMatchObject({ outline: '2px solid var(--accent)', 'outline-offset': '2px' });
  });

  it('gives the base rule no weight, so every ring a component draws still wins', () => {
    const [rule] = rulesFor(controlsCss, BASE_FOCUS);
    expect(specificity(rule.selector)).toEqual([0, 0, 0]);
  });

  it('draws the ring of a text field just inside it, of no weight either', () => {
    const [rule] = rulesFor(controlsCss, FIELD_FOCUS);
    expect(rule, 'no text field focus rule in controls.css').toBeDefined();
    expect(declarations(rule)['outline-offset']).toBe('-1px');
    // Only :where() groups at the top level: specificity 0 by definition (the
    // css-diff helper cannot read nested brackets).
    const groups = topLevelGroups(rule.selector);
    expect(groups.length).toBe(2);
    for (const group of groups) expect(group).toMatch(/^:where\(.*\)$/);
  });

  it('is not taken away from the controls that showed the browser\'s ring', () => {
    const classes = ['settings-search-input', 'runs-button', 'run-split-main', 'file-picker-filter', 'modal-close', 'run-split-toggle'];
    const allowed = squash('.run-split-button > .btn:focus-visible');
    const offenders: string[] = [];
    for (const file of cssFiles(resolve(__dirname, '..'))) {
      postcss.parse(readFileSync(file, 'utf8')).walkRules(rule => {
        for (const selector of rule.selectors) {
          if (squash(selector) === allowed) continue;
          if (!classes.some(name => new RegExp(`\\.${name}(?![\\w-])`).test(selector))) continue;
          const decls = declarations(rule);
          const none = /^(none|0)(\s|$)/.test(decls.outline ?? '') || decls['outline-style'] === 'none';
          if (none) offenders.push(`${file.slice(STYLES.length - 'styles'.length)}: ${selector}`);
        }
      });
    }
    expect(offenders).toEqual([]);
  });

  it('is drawn round a range slider too, clear of its thumb', () => {
    const offenders: string[] = [];
    postcss.parse(controlsCss).walkRules(rule => {
      if (/input\[type="range"\]/.test(rule.selector) && /^(none|0)(\s|$)/.test(declarations(rule).outline ?? '')) offenders.push(rule.selector);
    });
    expect(offenders).toEqual([]);
    const [rule] = rulesFor(controlsCss, 'input[type="range"]:focus-visible');
    expect(rule, 'no focus rule for the range slider in controls.css').toBeDefined();
    expect(declarations(rule)).toEqual({ 'outline-offset': '6px' });
  });

  it('shows the Run split button\'s ring once: on the wrapper, not on its halves', () => {
    const [rule] = rulesFor(readStyle('ux/run-button.css'), '.run-split-button > .btn:focus-visible');
    expect(rule, 'no rule .run-split-button > .btn:focus-visible').toBeDefined();
    expect(declarations(rule).outline).toBe('none');
    const [wrapper] = rulesFor(readStyle('shell.css'), '.run-split-button:focus-within');
    expect(declarations(wrapper).outline).toMatch(/^2px solid /);
  });

  it('reads in the accent at 3:1 on the surface of every built-in palette', () => {
    const weak = APPLIED.filter(set => set.builtIn)
      .map(set => ({ id: set.id, ratio: contrast(resolveColor(set.tokens.accent), resolveColor(set.tokens.surface)) }))
      .filter(item => item.ratio < 3);
    expect(weak).toEqual([]);
  });
});

// The Fluorescence palette: it can be picked, named in both languages and is
// there again after a reload, and its text reads at 4.5:1 (WCAG AA) on every
// ground the editor puts text on, also where the editor's stylesheets use a
// fixed colour, white on a status colour, or opacity (styles/fluorescence.css).
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import postcss, { type Rule } from 'postcss';
import { afterEach, describe, expect, it, vi } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import {
  applyPalette, BUILT_IN_PALETTES, completePalette, paletteDisplayName, setActivePaletteId, systemDefaultPaletteId, type PaletteToken,
} from '../state/palettes';
import { contrastRatio, hexColor, parseColor, textColorOn } from '../utils/typeColors';

const STYLES = resolve(__dirname, '../styles');
const PREFIX = ':root[data-palette="fluorescence"]';
const sheet = postcss.parse(readFileSync(join(STYLES, 'fluorescence.css'), 'utf8'));

const palette = BUILT_IN_PALETTES.find(entry => entry.id === 'fluorescence')!;
const tokens = completePalette(palette).dark;

type Rgb = [number, number, number];
const mix = (a: Rgb, b: Rgb, share: number) => a.map((channel, i) => channel * share + b[i] * (1 - share)) as Rgb;
/** `token`, or `token NN%` over a second token. */
function colour(spec: string): Rgb {
  const [, token, share, ground] = /^([\w-]+)(?: (\d+)% over ([\w-]+))?$/.exec(spec)!;
  const own = parseColor(tokens[token as PaletteToken])!;
  return share ? mix(own, parseColor(tokens[ground as PaletteToken])!, Number(share) / 100) : own;
}
const hex = (rgb: Rgb) => hexColor(`rgb(${rgb.join(' ')})`)!;
const ratio = (text: Rgb, ground: Rgb) => contrastRatio(hex(text), hex(ground));

// Every ground the editor puts text on: the panels, for any text; the tints of the
// accent (a chosen row, a filter, a role) and of a status (a message, a badge), for
// the texts drawn on them.
const PANELS = ['canvas', 'surface', 'surface-2', 'surface-3', 'accent-light', 'code-bg', 'tooltip-bg'];
const ACCENT_TINTS = ['accent 16% over surface', 'accent 22% over surface', 'accent 14% over surface-2'];
const PLAIN_TEXT = ['text', 'text-2'];
const ACCENT_TEXT = ['accent', 'accent-dark', 'text-link', 'code-keyword'];
const STATUS_TEXT = ['danger', 'warning', 'success', 'info'];
const OTHER_TEXT = ['text-3', 'text-muted', 'code-fg', 'code-comment'];

function groundsOf(token: string): string[] {
  if (STATUS_TEXT.includes(token)) return [...PANELS, `${token} 16% over surface`];
  if (OTHER_TEXT.includes(token)) return PANELS;
  return [...PANELS, ...ACCENT_TINTS, ...(PLAIN_TEXT.includes(token) ? STATUS_TEXT.map(status => `${status} 24% over surface`) : [])];
}

describe('picking Fluorescence', () => {
  afterEach(async () => {
    localStorage.clear();
    await setLanguage('en');
    vi.resetModules();
    applyPalette('light');
  });

  it('has a name and a description in English and in Spanish', async () => {
    expect(paletteDisplayName(palette, i18n.t)).toBe('Fluorescence');
    const english = i18n.t(palette.descriptionKey!);
    expect(english).toBe(palette.description);
    await setLanguage('es');
    expect(paletteDisplayName(palette, i18n.t)).toBe('Fluorescencia');
    expect(i18n.exists(palette.descriptionKey!)).toBe(true);
    expect(i18n.t(palette.descriptionKey!)).not.toBe(english);
  });

  it('is what the editor starts with after it was picked, and only then', async () => {
    expect(['light', 'dark']).toContain(systemDefaultPaletteId());
    setActivePaletteId('fluorescence');
    vi.resetModules();
    const reloaded = await import('../state/palettes');
    expect(reloaded.getActivePaletteId()).toBe('fluorescence');
    expect(document.documentElement.dataset.palette).toBe('fluorescence');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(document.documentElement.style.getPropertyValue('--canvas')).toBe('#09201e');
  });

  it('looks the same whichever of its two modes is asked for', () => {
    expect(palette.light).toEqual(palette.dark);
  });
});

describe('the text colours of Fluorescence', () => {
  it.each([...PLAIN_TEXT, ...ACCENT_TEXT, ...STATUS_TEXT, ...OTHER_TEXT])('%s reads at 4.5:1 on every ground it is drawn on', token => {
    const misses = groundsOf(token)
      .map(ground => ({ ground, ratio: ratio(colour(token), colour(ground)) }))
      .filter(pair => pair.ratio < 4.5);
    expect(misses).toEqual([]);
  });

  it('reads on a fill: dark text on the accent and on each status colour', () => {
    expect(textColorOn(tokens.accent)).toBe(tokens['accent-contrast']);
    for (const fill of ['accent', 'danger', 'warning', 'success', 'info']) {
      expect(ratio(colour('text-inverse'), colour(fill)), fill).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('shows focus, selection and links at 3:1 on the canvas and the panels', () => {
    for (const ground of ['canvas', 'surface', 'surface-2', 'surface-3']) {
      expect(ratio(colour('accent'), colour(ground)), ground).toBeGreaterThanOrEqual(3);
    }
  });
});

// ---------------------------------------------------------------- the stylesheets

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap(name => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) return cssFiles(full);
    return name.endsWith('.css') && name !== 'fluorescence.css' ? [full] : [];
  });
}
const tidy = (text: string) => text.replace(/\s+/g, ' ').replace(/"/g, "'").trim();

/** The selectors of the palette's own rules that set `prop`, without the prefix and the :is() around a list. */
function ownSelectors(prop: string): Map<string, string> {
  const found = new Map<string, string>();
  sheet.walkRules(rule => {
    rule.walkDecls(prop, decl => {
      const rest = rule.selector.slice(PREFIX.length).trim();
      const list = /^:is\(([\s\S]*)\)$/.exec(rest)?.[1];
      for (const selector of list ? postcss.list.comma(list) : [rest]) found.set(tidy(selector), decl.value);
    });
  });
  return found;
}
const value = (rule: Rule, prop: RegExp) => {
  let found = '';
  rule.walkDecls(prop, decl => { found = decl.value; });
  return found;
};

describe('styles/fluorescence.css', () => {
  it('touches no other palette: every selector starts with the attribute of this one', () => {
    const strays: string[] = [];
    sheet.walkRules(rule => { strays.push(...rule.selectors.filter(selector => !selector.startsWith(PREFIX))); });
    expect(strays).toEqual([]);
  });

  it('has an answer for every fixed text colour that does not read on its panels, and for white on a status fill', () => {
    const own = ownSelectors('color');
    const unanswered: string[] = [];
    for (const file of cssFiles(STYLES)) {
      postcss.parse(readFileSync(file, 'utf8')).walkRules(rule => {
        const text = value(rule, /^color$/);
        const rgb = parseColor(text);
        if (!rgb) return;
        const onStatus = /var\(--(danger|warning|success|info|accent)\b/.test(value(rule, /^background(-color)?$/)) && hex(rgb) === '#ffffff';
        // Near-black text is only ever drawn on a light fill.
        const onPanel = ratio(rgb, colour('surface-2')) < 4.5 && contrastRatio(hex(rgb), '#000000') > 2;
        if (!onStatus && !onPanel) return;
        unanswered.push(...rule.selectors.map(tidy).filter(selector => !own.has(selector)));
      });
    }
    expect(unanswered).toEqual([]);
  });

  it('keeps a destructive button readable under the pointer, where the shared rule would put a panel under its petrol text', () => {
    expect(ownSelectors('color').get('.bn-ui-button-danger')).toBe('var(--text-inverse)');
    expect(ratio(colour('text-inverse'), colour('surface-2'))).toBeLessThan(4.5);
    const fill = ownSelectors('background').get('.bn-ui-button-danger:hover') ?? '';
    const [, token, share] = /^color-mix\(in srgb, var\(--([\w-]+)\) (\d+)%, white\)$/.exec(fill) ?? [];
    expect(token, `the background under the pointer: '${fill}'`).toBe('danger');
    const ground = mix(colour(token), [255, 255, 255], Number(share) / 100);
    expect(ratio(colour('text-inverse'), ground)).toBeGreaterThanOrEqual(4.5);
  });

  it('dims a text only as far as the muted colour still reads on a card', () => {
    const dimmed = [...ownSelectors('opacity')].filter(([selector]) => !selector.startsWith('.wf-tab-close'));
    expect(dimmed.length).toBeGreaterThan(10);
    for (const [selector, opacity] of dimmed) {
      for (const card of ['surface', 'surface-2']) {
        const seen = mix(colour('text-muted'), colour(card), Number(opacity));
        expect(ratio(seen, colour(card)), `${selector} on ${card}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it('keeps a muted node readable: full opacity, its header on a panel colour', () => {
    expect(ownSelectors('opacity').get('.bio-node.muted')).toBe('1');
    expect(ownSelectors('--text').get('.bio-node.muted')).toBe('var(--muted)');
    expect(ownSelectors('background').get('.bio-node.muted .bio-node-header')).toBe('var(--surface-2)');
    expect(ratio(colour('text-2'), colour('surface-2'))).toBeGreaterThanOrEqual(4.5);
  });
});

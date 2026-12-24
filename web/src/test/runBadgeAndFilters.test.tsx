// The count badges of Run and Runs stay below the window's top edge and read
// in every palette, and the Runs status filters form a grid of three columns.
// The stylesheets are read as text (the test environment does not lay them
// out); the drawn geometry is measured in the browser spec cp-104-polish.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { render, screen } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import RunButton from '../components/layout/RunButton';
import RunFilters from '../components/layout/runs/RunFilters';
import i18n, { setLanguage } from '../i18n';
import { BUILT_IN_PALETTES, completePalette, type ThemePalette } from '../state/palettes';
import type { RunRecord } from '../types';
import { contrastRatio, parseColor } from '../utils/typeColors';
import { installTestCommands, type TestCommands } from './helpers/commands';

const readCss = (name: string) => readFileSync(resolve(process.cwd(), 'src/styles/ux', name), 'utf8');
const runButtonCss = readCss('run-button.css');
const runsCss = readCss('runs.css');

/** The declarations of the first rule whose selector is exactly `selector`. */
function rule(css: string, selector: string): string {
  const escaped = selector.replace(/[.[\]()*+?^$|\\>]/g, '\\$&');
  const match = new RegExp(`(?:^|[}/])\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(css);
  expect(match, `no rule for ${selector}`).not.toBeNull();
  return match![1];
}
function value(declarations: string, property: string): string {
  const match = new RegExp(`(?:^|;|\\s)${property}:\\s*([^;]+);`).exec(declarations);
  expect(match, `no ${property}`).not.toBeNull();
  return match![1].trim();
}
const px = (text: string) => Number(/^(-?[\d.]+)px$/.exec(text)?.[1] ?? Number.NaN);
/** The spread of a ring drawn as `box-shadow: 0 0 0 <spread> <colour>`. */
const ringSpread = (shadow: string) => px(/^0 0 0 (-?[\d.]+px)\b/.exec(shadow)?.[1] ?? '');

// The Run and Runs buttons are 28 px tall and start 8 px below the window's
// top edge; a ring 3 px clear of that edge goes at most 5 px above the button.
const ABOVE_THE_BUTTON = 5;

describe('the count on a blocked Run', () => {
  const mark = rule(runButtonCss, '.run-blocked-mark');

  it('keeps its ring 3 px below the window\'s top edge, on the button\'s corner', () => {
    const top = px(value(mark, 'top'));
    const spread = ringSpread(value(mark, 'box-shadow'));
    expect(spread).toBeGreaterThan(0);
    expect(-top + spread).toBeLessThanOrEqual(ABOVE_THE_BUTTON);
    const right = px(value(mark, 'right'));
    expect(right).toBeGreaterThanOrEqual(-5);
    expect(right).toBeLessThanOrEqual(-4);
    expect(value(mark, 'position')).toBe('absolute');
    expect(value(mark, 'pointer-events')).toBe('none');
  });

  it('is a round count of 14 px, the number in the middle', () => {
    expect(value(mark, 'min-width')).toBe('14px');
    expect(value(mark, 'height')).toBe('14px');
    expect(value(mark, 'justify-content')).toBe('center');
    expect(value(mark, 'border-radius')).toBe('999px');
  });

  it('keeps the button one width whether it shows or not: the room beside the label is always there', () => {
    // Set on the button itself, not on a state that only exists with the count.
    const room = px(value(rule(runButtonCss, '.run-split-button > .run-split-main'), 'padding-right'));
    expect(room).toBeGreaterThan(10);
    expect(runButtonCss).not.toMatch(/:has\(\s*\.run-blocked-mark/);
    // Stop adds the 1 px right border Run leaves to the seam, and takes it off the room.
    expect(value(rule(runButtonCss, '.run-split-button.is-running .run-split-main'), 'border')).toMatch(/^1px solid/);
    expect(px(value(rule(runButtonCss, '.run-split-button.is-running > .run-split-main'), 'padding-right'))).toBe(room - 1);
  });
});

describe('the colours of the Run count', () => {
  // A dark theme as the theme maker in Settings saves it (the one of paletteCascade.test.ts).
  const MAKER_DARK: ThemePalette = {
    id: 'custom-night-probe', name: 'Night probe', description: '', preview: [], mode: 'dark', light: {},
    dark: {
      canvas: '#111111', surface: '#1a1a1a', text: '#eeeeee', accent: '#1d4ed8', border: '#3a3a3a',
      danger: '#f87171', warning: '#fbbf24', success: '#4ade80', info: '#60a5fa',
    },
  };
  type Rgb = [number, number, number];
  function resolveColor(text: string): Rgb {
    const mixed = /^color-mix\(in srgb,\s*(.+?)\s+(\d+(?:\.\d+)?)%,\s*(.+)\)$/.exec(text.trim());
    if (mixed) {
      const share = Number(mixed[2]) / 100;
      const a = resolveColor(mixed[1]);
      const b = resolveColor(mixed[3]);
      return a.map((channel, i) => channel * share + b[i] * (1 - share)) as Rgb;
    }
    const rgb = parseColor(text.trim());
    if (!rgb) throw new Error(`cannot read colour ${text}`);
    return rgb;
  }
  const hex = (rgb: Rgb) => `#${rgb.map(c => Math.round(c).toString(16).padStart(2, '0')).join('')}`;
  const mark = rule(runButtonCss, '.run-blocked-mark');

  it('draws the warning colour as its ring and tint, and the number in the text colour', () => {
    expect(value(mark, 'box-shadow')).toBe('0 0 0 1px var(--warning)');
    expect(value(mark, 'background')).toMatch(/^color-mix\(in srgb, var\(--warning\) \d+%, var\(--surface\)\)$/);
    expect(value(mark, 'color')).toBe('var(--text)');
  });

  it.each([...BUILT_IN_PALETTES, MAKER_DARK].map(palette => [palette.id, palette] as const))(
    'reads at 4.5:1 in the palette %s',
    (_id, palette) => {
      // Only the set of the palette's own mode is ever applied to the page.
      const tokens = completePalette(palette)[palette.mode ?? 'light'];
      const fill = value(mark, 'background').replace(/var\(--([\w-]+)\)/g, (_, token: string) => tokens[token as keyof typeof tokens]);
      const text = tokens[value(mark, 'color').replace(/^var\(--|\)$/g, '') as keyof typeof tokens];
      expect(contrastRatio(hex(resolveColor(text)), hex(resolveColor(fill))), `${text} on ${fill}`).toBeGreaterThanOrEqual(4.5);
    },
  );
});

describe('the count on Runs', () => {
  it('keeps its ring 3 px below the window\'s top edge', () => {
    const badge = rule(runButtonCss, '.runs-button-badge');
    const spread = ringSpread(value(badge, 'box-shadow'));
    expect(spread).toBe(1.5);
    expect(-px(value(badge, 'top')) + spread).toBeLessThanOrEqual(ABOVE_THE_BUTTON);
    // The side padding of the Runs button keeps "99+" clear of its label at this offset.
    expect(value(badge, 'right')).toBe('-6px');
    // As much room on the other side, so that the label stays in the middle.
    const button = rule(runButtonCss, '.topbar .runs-button');
    expect(value(button, 'padding-left')).toBe('22px');
    expect(value(button, 'padding-right')).toBe('22px');
  });
});

describe('the Run button with problems', () => {
  let commands: TestCommands;
  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });
  afterEach(() => commands.dispose());

  it('shows only the count on its corner, and still names the problems', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" blockedCount={3} />);
    const main = document.querySelector('button.run-split-main') as HTMLButtonElement;
    const mark = main.querySelector('.run-blocked-mark')!;
    expect(mark.textContent).toBe('3');
    expect(mark.querySelector('svg')).toBeNull();
    expect(mark).toHaveAttribute('aria-hidden', 'true');
    expect(main.getAttribute('aria-label')).toContain('3 issues block this run');
    expect(main).toHaveAttribute('title', main.getAttribute('aria-label'));
  });
});

function run(run_id: string, status: RunRecord['status'], interrupted = false): RunRecord {
  return {
    run_id, status, workflow_name: run_id, execution_plan: [], previews: {}, artifacts: {}, node_outputs: {},
    node_statuses: interrupted ? [{ node_id: 'a', status: 'skipped', skip_reason: 'interrupted' }] : [],
  };
}

describe('the Runs status filters', () => {
  it('are a grid of three columns that a long translation widens, with chips that are never cut', () => {
    const filters = rule(runsCss, '.run-filters');
    expect(value(filters, 'display')).toBe('grid');
    expect(value(filters, 'grid-template-columns')).toBe('repeat(3, minmax(max-content, 1fr))');
    expect(value(filters, 'gap')).toBe('4px');
    expect(value(filters, 'width')).toBe('100%');
    const chip = rule(runsCss, '.run-filter');
    expect(value(chip, 'white-space')).toBe('nowrap');
    expect(chip).not.toMatch(/overflow|text-overflow|flex-wrap/);
    expect(filters).not.toMatch(/flex-wrap/);
  });

  it('put five chips, or six with the interrupted one, straight into the grid', () => {
    const runs = [run('a', 'completed'), run('b', 'error'), run('c', 'cancelled')];
    const { rerender } = render(<RunFilters runs={runs} value="all" onChange={() => undefined} t={i18n.t as TFunction} />);
    const group = screen.getByRole('radiogroup');
    expect([...group.children].map(child => child.getAttribute('role'))).toEqual(Array(5).fill('radio'));
    rerender(<RunFilters runs={[...runs, run('d', 'cancelled', true)]} value="all" onChange={() => undefined} t={i18n.t as TFunction} />);
    expect([...group.children].map(child => child.getAttribute('role'))).toEqual(Array(6).fill('radio'));
  });
});

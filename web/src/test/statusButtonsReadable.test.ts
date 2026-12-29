// Text on a status colour (danger, warning, success, info), solid or as a tint,
// reads at 4.5:1 (WCAG AA) in every theme and in every state of the control:
// at rest, under the pointer, pressed and focused. The colours are computed
// from the stylesheets, so a new theme is measured by itself, and a new rule
// that paints a status colour fails the first test until it has a place below.
// A disabled control is left out, as WCAG 1.4.3 does.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { cleanup, render } from '@testing-library/react';
import { createElement } from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import ErrorBoundary from '../components/layout/ErrorBoundary';
import {
  applyPalette, BUILT_IN_PALETTES, clearPaletteOverrides, getActivePaletteId, removeCustomPalette,
  upsertCustomPalette, type ThemePalette,
} from '../state/palettes';
import { contrastRatio, parseColor } from '../utils/typeColors';
import { appliesTo, paintedText, RULES, STATES, type State } from './helpers/paintedText';

// Themes a person can have besides the built-in ones: a light and a dark one as
// the theme maker in Settings saves them, once with status colours of its own that
// are neither dark nor light and once with the colours the maker starts from, and
// a copy of Fluorescence under another id.
const OWN_STATUS = { danger: '#e0483e', warning: '#c98a1b', success: '#3a9d5d', info: '#4f86d9' };
const MAKER_STATUS = { danger: '#dc2626', warning: '#f59e0b', success: '#16a34a', info: '#2563eb' };
const OWN_THEMES: ThemePalette[] = [
  {
    id: 'custom-light-probe', name: 'Light probe', description: '', preview: [], mode: 'light', dark: {},
    light: { canvas: '#f4f1ec', surface: '#ffffff', text: '#22201c', accent: '#0b6e66', border: '#d8d2c6', ...OWN_STATUS },
  },
  {
    id: 'custom-dark-probe', name: 'Dark probe', description: '', preview: [], mode: 'dark', light: {},
    dark: { canvas: '#111111', surface: '#1a1a1a', text: '#eeeeee', accent: '#5eb8ff', border: '#3a3a3a', ...OWN_STATUS },
  },
  {
    id: 'custom-light-maker', name: 'Light as the maker starts', description: '', preview: [], mode: 'light', dark: {},
    light: { canvas: '#eef3f4', surface: '#ffffff', text: '#1d2930', accent: '#0d9488', border: '#d9e1e5', ...MAKER_STATUS },
  },
  {
    id: 'custom-dark-maker', name: 'Dark with the status colours of the maker', description: '', preview: [], mode: 'dark', light: {},
    dark: { canvas: '#0f172a', surface: '#1e293b', text: '#f1f5f9', accent: '#2dd4bf', border: '#475569', ...MAKER_STATUS },
  },
  { ...BUILT_IN_PALETTES.find(palette => palette.id === 'fluorescence')!, id: 'my-fluorescence', base: 'fluorescence' },
];
const THEMES = [...BUILT_IN_PALETTES, ...OWN_THEMES];

const SURFACE = 'background: var(--surface)';
const onSurface = (html: string) => `<div style="${SURFACE}">${html}</div>`;
const each = (values: string[], html: (value: string) => string) => onSurface(values.map(html).join(''));

/**
 * Every text on a status colour, in the markup its component draws. `data-read`
 * marks the texts; with the value "hover" one that has the colour under it only then.
 */
const PLACES: Record<string, string> = {
  'the button of a dialog that deletes': onSurface('<button class="bn-ui-button bn-ui-button-danger" data-read>Delete</button>'),
  'the problem count on the left rail': '<nav class="left-rail" style="background: var(--surface)"><button class="rail-btn"><span class="rail-badge" data-tone="danger" data-read>2</span></button></nav>',
  'the mark of a failed step': '<div class="bio-node" style="background: var(--surface)"><div class="bio-node-header"><span class="node-run-badge is-error" data-read>!</span></div></div>',
  'a comment pin': '<div style="background: var(--canvas)"><button class="collab-comment-pin open" data-read>1</button><button class="collab-comment-pin resolved" data-read>1</button></div>',
  'delete on the toolbar of a step': '<div class="bio-node-toolbar" style="background: var(--surface)"><div class="selection-toolbar-buttons"><button class="danger" data-read>x</button></div></div>',
  'delete in a menu': onSurface('<button class="bio-context-item danger" data-read>Delete</button>'),
  'the collaboration button': each(['warning', 'live', 'error'], tone => `<button class="collab-badge btn btn-sm" data-tone="${tone}" data-read><span class="collab-badge-label" data-read>Live</span><span class="collab-badge-credits" data-read>12</span></button>`),
  'an error in the version history': onSurface('<div class="collab-sheet-error" data-read>Error</div>'),
  'an error in the sign-in dialog': onSurface('<div class="auth-dialog-error" data-read>Error</div>'),
  'an action in the audit log': each(['added', 'removed', 'comment'], tone => `<span class="audit-action" data-tone="${tone}" data-read>Action</span>`),
  'a changed entry of two versions': each(['added', 'removed', 'modified'], change => `<div class="version-diff-cell" data-change="${change}"><div class="version-diff-label" data-read>Step</div><span data-read>FastQC</span></div>`),
  'the state of a mode in Settings': onSurface('<span class="collab-mode-pill online" data-read>On</span>'),
  'the state of a run in Compare runs': `<div class="diff-summary-col">${['ok', 'err', 'warn', 'run'].map(tone => `<div class="diff-status diff-status-${tone}" data-read>State</div>`).join('')}</div>`,
  'a row that differs in Compare runs': onSurface('<div class="diff-row differs"><div class="diff-cell" data-read>x<span class="diff-empty" data-read>-</span></div></div>'),
  'an error in the Outputs panel': onSurface('<div class="runtime-artifacts-error" data-read>Error</div>'),
  'a message in the Environments panel': onSurface('<div class="env-message ok" data-read>Done</div><div class="env-message err" data-read>Failed</div>'),
  'a step of the assistant': each(['thinking', 'tool-call', 'tool-result', 'tool-result failed'], kind => `<div class="ai-step-${kind}">${kind === 'thinking' ? '<button class="ai-step-toggle" data-read>Show</button>' : ''}<button class="ai-step-header ai-step-expand"><span class="ai-step-name" data-read>Search</span><span class="ai-step-state" data-read>done</span></button><pre class="ai-step-pre" data-read>{}</pre></div>`),
  'an error of the assistant': onSurface('<div class="ai-step-error" data-read>Error<div class="ai-error-hint" data-read>Try again</div></div>'),
  'the credits of the account': onSurface('<a class="cloud-account-credits" href="#" data-read>12</a>'),
  'Stop, and the count of what stops a run': onSurface('<div class="run-split-button is-running"><button class="btn btn-sm run-split-main is-stop" data-read="hover">Stop<span class="run-blocked-mark" data-read>2</span></button></div>'),
  'the Failed filter of the runs': onSurface('<button class="run-filter is-failed" role="radio" aria-checked="true" data-read>Failed<span class="run-filter-count" data-read>3</span></button>'),
  'what is wrong with a file, and the line where it is': onSurface('<div class="file-viewer"><p class="file-viewer-fault" data-read>Line 4</p><div class="file-text"><div class="file-text-line" data-fault="true" data-read><span class="file-text-number" data-read>4</span>x</div></div></div>'),
  'why a cell cannot hold a value, and the line of a fault in the text field': onSurface('<div class="file-table"><div class="file-table-cell"><span class="file-cell-field"><span class="file-cell-refused" data-read>No tab</span></span></div></div><div class="file-field-line" data-fault="true"><span data-read>4</span></div>'),
  'a hit of the search in a file': each(['', 'file-json-string', 'file-json-number', 'file-json-boolean', 'file-json-null'], kind => `<div class="file-viewer"><div class="file-json-line" data-chosen="true"><span class="${kind}" data-read>1<mark data-read>2</mark><mark data-current="true" data-read>3</mark></span></div></div>`),
};

/** Grounds in a status colour that carry no text, and those that only look like one. */
const WITHOUT_TEXT = [
  // Dots, marks and rings.
  '.collab-badge-dot', '.collab-menu-dot', '.wf-tab-dirty', '.inspector-status-dot:is(.is-completed, .is-cached)', '.inspector-status-dot.is-error',
  '.canvas-tip-warning::before', '.connection-chip::before', '.connection-chip[data-status="closed"]::before',
  // Bars that fill up.
  '.bio-node-download', '.bio-node-download-fill', '.queue-progress.is-completed .queue-progress-fill', '.queue-progress.is-error .queue-progress-fill',
  '.queue-progress.is-cancelled .queue-progress-fill', '.bio-xfer-done .bio-xfer-fill', '.bio-xfer-error .bio-xfer-fill',
  '.system-stats-fill[data-meter="cpu"]', '.system-stats-fill[data-meter="gpu"]', '.system-stats-fill[data-meter="vram"]',
  // The blue of a chosen file is that of a choice, not of a status.
  '.workspace-file-row.selected', '.workspace-file-row.selected:hover',
];

const start = getActivePaletteId();
beforeAll(() => OWN_THEMES.forEach(upsertCustomPalette));
afterAll(() => {
  OWN_THEMES.forEach(palette => removeCustomPalette(palette.id));
  clearPaletteOverrides();
  applyPalette(start);
});
afterEach(() => {
  cleanup();
  document.body.innerHTML = '';
});

// ---------------------------------------------------------------- nothing is left out

// Properties that hand a status colour on (--collab-state, --audit-tone, ...).
const tones = new Set(RULES.flatMap(rule => rule.declarations
  .filter(entry => /^--/.test(entry.prop) && /var\(--(danger|warning|success|info)\b/.test(entry.value)).map(entry => entry.prop)));

/** A red, an amber, a green or a blue, given as a fixed colour. */
function looksLikeStatus(literal: string): boolean {
  const rgb = parseColor(literal);
  if (!rgb) return false;
  const [max, min] = [Math.max(...rgb), Math.min(...rgb)];
  if (max - min < 80) return false;
  const [r, g, b] = rgb;
  const turn = max === r ? (g - b) / (max - min) : max === g ? 2 + (b - r) / (max - min) : 4 + (r - g) / (max - min);
  const hue = (turn * 60 + 360) % 360;
  return hue <= 12 || hue >= 348 || (hue >= 28 && hue <= 58) || (hue >= 88 && hue <= 162) || (hue >= 200 && hue <= 230);
}
function isStatusGround(value: string): boolean {
  if (value.includes('gradient(')) return false;
  if (/var\(--(danger|warning|success|info|highlight)\b/.test(value)) return true;
  if ([...value.matchAll(/var\((--[\w-]+)/g)].some(match => tones.has(match[1]))) return true;
  return (value.replace(/var\([^()]*\)/g, '').match(/#[0-9a-f]{3,8}\b|rgba?\([^()]*\)/gi) ?? []).some(looksLikeStatus);
}

describe('the places with text on a status colour', () => {
  it('hold every rule of the stylesheets that paints one', () => {
    const page = document.createElement('div');
    page.innerHTML = Object.values(PLACES).join('');
    document.body.append(page);
    // The element with the ground is the text's own or one around it.
    const carriers = [...page.querySelectorAll('*')].filter(element => element.matches('[data-read]') || element.querySelector('[data-read]'));
    const missing = RULES
      .filter(rule => rule.declarations.some(entry => /^background(-color)?$/.test(entry.prop) && isStatusGround(entry.value)))
      .filter(rule => !WITHOUT_TEXT.includes(rule.selector) && !carriers.some(element => appliesTo(element, rule.selector)))
      .map(rule => `${rule.file}: ${rule.selector}`);
    expect(missing).toEqual([]);
    // Some 2,500 rules against every place and state.
  }, 30_000);

  it('hold the one component that paints one by itself', () => {
    const src = resolve(__dirname, '..');
    const components = (dir: string): string[] => readdirSync(dir).flatMap(name => {
      const full = join(dir, name);
      if (statSync(full).isDirectory()) return name === 'test' ? [] : components(full);
      return name.endsWith('.tsx') && !name.includes('.test.') ? [full] : [];
    });
    const painting = components(src).filter(file => /\bbackground(Color)?:[^\n]*(var\(--(danger|warning|success|info)\b|#(ef4444|dc2626|f59e0b|22c55e|16a34a|3b82f6))/.test(readFileSync(file, 'utf8')));
    expect(painting.map(file => relative(src, file).replace(/\\/g, '/'))).toEqual(['components/layout/ErrorBoundary.tsx']);
    // Reads every component of the editor from the disk.
  }, 30_000);
});

// ---------------------------------------------------------------- the ratios

function faintTexts(): string[] {
  return [...document.body.querySelectorAll('[data-read]')].flatMap(element => (Object.keys(STATES) as State[]).flatMap(state => {
    if (element.getAttribute('data-read') === 'hover' && !(STATES[state] as readonly string[]).includes('hover')) return [];
    const seen = paintedText(element, state);
    return seen.ratio < 4.5 ? [`${element.className || element.tagName} ${state}: ${seen.text} on ${seen.ground}, ${seen.ratio.toFixed(2)}`] : [];
  }));
}

describe.each(THEMES.map(palette => [palette.id]))('text on a status colour in the theme %s', id => {
  it.each(Object.entries(PLACES))('reads on %s', (_place, html) => {
    applyPalette(id);
    document.body.innerHTML = html;
    expect(document.body.querySelector('[data-read]')).not.toBeNull();
    expect(faintTexts()).toEqual([]);
  });

  it('reads on the note of a part of the editor that broke', () => {
    applyPalette(id);
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const Broken = () => { throw new Error('broken'); };
    const { getByRole } = render(createElement(ErrorBoundary, { name: 'console', variant: 'inline', children: createElement(Broken) }));
    quiet.mockRestore();
    getByRole('alert').setAttribute('data-read', '');
    expect(faintTexts()).toEqual([]);
  });
});

describe('the danger fill under the pointer', () => {
  it.each(THEMES.map(palette => [palette.id]))('stays the danger colour, a step away from its text, in the theme %s', id => {
    applyPalette(id);
    document.body.innerHTML = PLACES['the button of a dialog that deletes'];
    const button = document.body.querySelector('button')!;
    const [rest, hover, pressed] = (['at rest', 'under the pointer', 'pressed'] as const).map(state => paintedText(button, state));
    expect(hover.text).toBe(rest.text);
    expect(hover.ratio).toBeGreaterThan(rest.ratio);
    // Still seen as the same fill: far nearer to it than to any panel.
    expect(contrastRatio(hover.ground, rest.ground)).toBeLessThan(1.35);
    expect(pressed).toEqual(hover);
  });
});

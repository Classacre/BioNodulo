import type { BrowserContext, Page } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { look, resizeTo, VIEWPORTS } from './look';

// Dialogs show their edge in every palette, every control shows one focus
// ring in the accent colour, the Run and Runs counts keep clear of the
// window's top edge and of the label, and the Runs filters form a grid.

const PKG = 'CP-104';

const smallCatalog = Object.fromEntries(
  ['input_file', 'text_preview', 'string_primitive'].map(id => [id, catalog[id]]),
);
const READY = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [], required_packages: [],
  env_id: 'env', env_ready: true, execution_ready: true, installable: true, errors: [], has_issues: false, summary: 'Ready.',
};
// A dark theme as the theme maker in Settings saves it.
const CUSTOM_DARK = {
  id: 'custom-look-night', name: 'Look night', description: '', preview: ['#ff8a3d', '#0f1a24', '#182634'], mode: 'dark', light: {},
  dark: { canvas: '#0f1a24', surface: '#182634', text: '#e6eef5', accent: '#ff8a3d', border: '#2f4458' },
};

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown> }
function template(nodes: TemplateNode[], edges: object[] = []) {
  return { version: '2.0', app: 'bionodulo', name: 'Polish', description: '', groups: [], nodes, edges };
}
const fileShown = template(
  [
    { id: 'file', type: 'input_file', position: [0, 0], params: { file: '' } },
    { id: 'show', type: 'text_preview', position: [360, 0], params: {} },
  ],
  [{ id: 'e1', from: { node: 'file', output: 'file' }, to: { node: 'show', input: 'file' } }],
);
/** `count` Text Preview nodes that nothing feeds: each is one problem that stops Run. */
const unfed = (count: number) => template(Array.from({ length: count }, (_, i) => ({
  id: `show${i}`, type: 'text_preview', position: [(i % 10) * 320, Math.floor(i / 10) * 240] as [number, number], params: {},
})));
const quiet = template([{ id: 'text', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } }]);

const pending = (count: number) => ({
  pending: Array.from({ length: count }, (_, i) => ({ run_id: `q-${i}`, status: 'pending', workflow_name: 'Queued', execution_plan: [], node_statuses: [] })),
  running: [],
});

async function openTemplate(editorHost: EditorHost, page: Page, graph: ReturnType<typeof template>, extra: Record<string, unknown> = {}) {
  editorHost.api({
    '/object_info': smallCatalog,
    '/manager/resolve': READY,
    '/workflow_templates': { templates: [{ id: 'polish', name: 'Polish', filename: 'polish.json', description: '', category: 'Testing', tags: [], tools: [], node_count: graph.nodes.length }] },
    '/workflow_templates/polish.json': graph,
    '/workspace/root': { root: 'D:\\workspace' },
    '/workspace/files': { path: '.', entries: [{ name: 'data', path: 'data', type: 'directory' }] },
    ...extra,
  });
  await editorHost.open('/?template=polish');
  await expect(page.locator('.react-flow__node')).toHaveCount(graph.nodes.length);
  await page.evaluate(() => document.fonts.ready);
}

async function usePalette(context: BrowserContext, palette: string) {
  await context.addInitScript(({ id, custom }) => {
    localStorage.setItem('bionodulo.palette', id);
    localStorage.setItem('bionodulo.customPalettes', JSON.stringify([custom]));
  }, { id: palette, custom: CUSTOM_DARK });
}

// ---------------------------------------------------------------- colours
type Rgb = [number, number, number];
const channel = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
const luminance = ([r, g, b]: Rgb) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
const contrast = (a: Rgb, b: Rgb) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const rgbOf = (css: string): Rgb => {
  const parts = /rgba?\(([^)]+)\)/.exec(css)?.[1].split(/[ ,/]+/).filter(Boolean).map(Number) ?? [];
  return [parts[0], parts[1], parts[2]];
};
const hexRgb = (hex: string): Rgb => [1, 3, 5].map(i => parseInt(hex.trim().slice(i, i + 2), 16)) as Rgb;

/** The colours of a screenshot at these points, decoded in a blank page of the same browser. */
async function pixels(context: BrowserContext, png: Buffer, points: Array<[number, number]>): Promise<Rgb[]> {
  const blank = await context.newPage();
  try {
    return await blank.evaluate(async ({ data, at }) => {
      const image = new Image();
      image.src = `data:image/png;base64,${data}`;
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = image.width;
      canvas.height = image.height;
      const draw = canvas.getContext('2d')!;
      draw.drawImage(image, 0, 0);
      return at.map(([x, y]) => Array.from(draw.getImageData(x, y, 1, 1).data).slice(0, 3) as [number, number, number]);
    }, { data: png.toString('base64'), at: points });
  } finally {
    await blank.close();
  }
}

/** The contrast of the top dialog's left edge against the page 3 px outside it, as drawn. */
async function dialogEdge(page: Page, context: BrowserContext) {
  const dialog = page.locator('.modal-content').last();
  await expect(dialog).toBeVisible();
  // The dialog scales in for 150 ms.
  await page.waitForTimeout(400);
  const box = (await dialog.boundingBox())!;
  const x = Math.floor(box.x + 0.5);
  const y = Math.round(box.y + Math.min(box.height / 2, 120));
  const [outside, edge] = await pixels(context, await page.screenshot(), [[x - 3, y], [x, y]]);
  return contrast(outside, edge);
}

/** Escape until no dialog is open (the first one may only leave a field). */
async function closeDialogs(page: Page) {
  for (let i = 0; i < 3 && await page.locator('.modal-content').count(); i++) {
    await page.keyboard.press('Escape');
    await page.waitForTimeout(150);
  }
  await expect(page.locator('.modal-content')).toHaveCount(0);
}

test.describe('the edge of a dialog', () => {
  for (const [palette, border] of [['contrast', true], ['dark', true], [CUSTOM_DARK.id, true], ['light', false]] as const) {
    test(`shows on the dimmed page in the palette ${palette}`, async ({ editorHost, page, context }) => {
      await usePalette(context, palette);
      await openTemplate(editorHost, page, fileShown);
      for (const size of VIEWPORTS) {
        await resizeTo(page, size);
        // Each dialog is read once its content is in: a dialog that loads on first use is a smaller box until then.
        const dialogs = [
          ['Export workflow', 'Control+e', page.getByRole('dialog', { name: 'Export workflow' })],
          ['Settings', 'Control+,', page.locator('.settings-section-tabs')],
          ['palette', 'Control+k', page.locator('.modal-content input').first()],
        ] as const;
        for (const [name, keys, ready] of dialogs) {
          await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
          await page.keyboard.press(keys);
          await expect(ready).toBeVisible();
          const ratio = await dialogEdge(page, context);
          const width = await page.locator('.modal-content').last().evaluate(el => getComputedStyle(el).borderTopWidth);
          expect(width, `${name} border in ${palette}`).toBe(border ? '1px' : '0px');
          expect(ratio, `${name} at ${size.width} in ${palette}: ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(1.5);
          await closeDialogs(page);
        }
      }
      if (palette === 'contrast') {
        await page.keyboard.press('Control+,');
        await expect(page.locator('.settings-section-tabs')).toBeVisible();
        await page.waitForTimeout(400);
        await look(page, PKG, '1-contrast-settings');
      }
    });
  }
});

interface Ring { style: string; width: string; color: string; focusVisible: boolean; wrapper: { style: string; width: string } | null; border: string }
/** Focuses the element after a key press, as the keyboard would, and reads its ring once it has eased in. */
async function ringOf(page: Page, selector: string): Promise<Ring> {
  await page.keyboard.press('Shift');
  const element = page.locator(selector).first();
  await element.evaluate(el => (el as HTMLElement).focus());
  await page.waitForTimeout(350);
  return element.evaluate(el => {
    const style = getComputedStyle(el);
    const wrapper = el.closest('.run-split-button');
    const outer = wrapper ? getComputedStyle(wrapper) : null;
    return {
      style: style.outlineStyle, width: style.outlineWidth, color: style.outlineColor, focusVisible: el.matches(':focus-visible'),
      wrapper: outer ? { style: outer.outlineStyle, width: outer.outlineWidth } : null, border: style.borderTopColor,
    };
  });
}

test.describe('the keyboard focus', () => {
  for (const palette of ['light', 'dark', 'contrast', CUSTOM_DARK.id]) {
    test(`is one ring in the accent colour on every control, in the palette ${palette}`, async ({ editorHost, page, context }) => {
      await usePalette(context, palette);
      await openTemplate(editorHost, page, fileShown);
      const token = (name: string) => page.evaluate(n => getComputedStyle(document.documentElement).getPropertyValue(`--${n}`).trim(), name);
      const accent = hexRgb(await token('accent'));
      const text = hexRgb(await token('text'));
      const accentRing = (ring: Ring, name: string) => {
        expect(ring.focusVisible, name).toBe(true);
        expect([ring.style, ring.width], name).toEqual(['solid', '2px']);
        expect(rgbOf(ring.color), name).toEqual(accent);
      };

      accentRing(await ringOf(page, '.topbar .runs-button'), 'Runs');
      for (const part of ['button.run-split-main', '.run-split-toggle']) {
        const ring = await ringOf(page, part);
        expect(ring.style, part).toBe('none');
        expect(ring.wrapper, part).toEqual({ style: 'solid', width: '2px' });
      }
      // The node that has the keyboard keeps its dashed ring in the text colour.
      const nodeRing = await ringOf(page, '.react-flow__node');
      expect([nodeRing.style, nodeRing.width]).toEqual(['dashed', '2px']);
      expect(rgbOf(nodeRing.color)).toEqual(text);

      // A .text-input marks its focus by its border, as before.
      await page.locator('.topbar .runs-button').click();
      const search = await ringOf(page, '.runs-drawer-search');
      expect(search.style).toBe('none');
      expect(rgbOf(search.border)).toEqual(accent);
      await page.locator('.topbar .runs-button').click();

      await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
      await page.keyboard.press('Control+,');
      accentRing(await ringOf(page, '.settings-search-input'), 'Settings search');
      accentRing(await ringOf(page, '.modal-content .modal-close'), 'close X');
      await closeDialogs(page);

      await page.getByRole('button', { name: /^Browse for/ }).first().click();
      accentRing(await ringOf(page, '.file-picker-filter'), 'file picker filter');
      if (palette === 'light') await look(page, PKG, '2-file-picker-filter-focus');
    });
  }
});

/** The Run count and the Runs count with their rings, the label boxes and the window distance. */
async function badges(page: Page) {
  return page.evaluate(() => {
    const read = (buttonSelector: string, badgeSelector: string, labelSelector: string | null) => {
      const button = document.querySelector(buttonSelector)!;
      const host = labelSelector ? button.querySelector(labelSelector)! : button;
      const word = [...host.childNodes].find(node => node.nodeType === Node.TEXT_NODE && node.textContent?.trim());
      const range = document.createRange();
      range.selectNodeContents(word!);
      const label = range.getBoundingClientRect();
      const badge = button.querySelector(badgeSelector) as HTMLElement | null;
      if (!badge || getComputedStyle(badge).visibility === 'hidden') return { width: button.getBoundingClientRect().width, badge: null };
      const box = badge.getBoundingClientRect();
      const spread = Number(/0px 0px 0px ([\d.]+)px/.exec(getComputedStyle(badge).boxShadow)?.[1] ?? 0);
      const ring = { left: box.left - spread, top: box.top - spread, right: box.right + spread, bottom: box.bottom + spread };
      const gap = Math.max(ring.left - label.right, label.left - ring.right, ring.top - label.bottom, label.top - ring.bottom);
      return { width: button.getBoundingClientRect().width, badge: { top: ring.top, gap, text: badge.textContent || badge.dataset.count, icon: Boolean(badge.querySelector('svg')) } };
    };
    return {
      run: read('button.run-split-main', '.run-blocked-mark', '.run-split-label'),
      runs: read('.topbar .runs-button', '.runs-button-badge', null),
    };
  });
}

test.describe('the counts on Run and Runs', () => {
  for (const language of ['en', 'es'] as const) {
    test(`keep clear of the window's top and of the label, and Run keeps one width (${language})`, async ({ editorHost, page, context }) => {
      if (language === 'es') await context.addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
      const widths: Record<string, number[]> = {};
      for (const count of [0, 1, 100]) {
        await openTemplate(editorHost, page, count === 0 ? quiet : unfed(count), { '/queue': pending(count) });
        if (count > 0) await expect(page.locator('.run-blocked-mark')).toHaveText(String(count), { timeout: 15_000 });
        else await page.waitForTimeout(2_500);
        await expect(page.locator('button.run-split-main')).toContainText(language === 'es' ? 'Ejecutar' : 'Run');
        for (const size of VIEWPORTS) {
          await resizeTo(page, size);
          const seen = await badges(page);
          (widths[size.width] ??= []).push(seen.run.width);
          if (count === 0) {
            expect(seen.run.badge).toBeNull();
            continue;
          }
          const where = `${count} at ${size.width} (${language})`;
          expect(seen.run.badge!.text, where).toBe(String(count));
          expect(seen.run.badge!.icon, where).toBe(false);
          expect(seen.run.badge!.top, `Run count ${where}: ${seen.run.badge!.top}`).toBeGreaterThanOrEqual(3);
          expect(seen.run.badge!.gap, `Run count to label ${where}: ${seen.run.badge!.gap}`).toBeGreaterThanOrEqual(2);
          expect(seen.runs.badge!.top, `Runs count ${where}: ${seen.runs.badge!.top}`).toBeGreaterThanOrEqual(3);
          expect(seen.runs.badge!.gap, `Runs count to label ${where}: ${seen.runs.badge!.gap}`).toBeGreaterThanOrEqual(2);
        }
        if (count === 100) await look(page, PKG, `3-counts-100-${language}`);
      }
      for (const [size, list] of Object.entries(widths)) {
        expect(list.every(width => Math.abs(width - list[0]) < 0.01), `Run width at ${size}: ${list.join(' / ')}`).toBe(true);
      }
    });
  }
});

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
function feed({ running, finished, failed, interrupted = 0 }: { running: number; finished: number; failed: number; interrupted?: number }) {
  const runs = (status: string, count: number, tag = '', skipped = false) => Array.from({ length: count }, (_, i) => ({
    run_id: `${status}-${tag}${i}`, status, workflow_name: `Run ${i}`, start_time: minutesAgo(10 + i), end_time: minutesAgo(9 + i),
    execution_plan: ['a'], node_statuses: skipped ? [{ node_id: 'a', status: 'skipped', skip_reason: 'interrupted' }] : [],
  }));
  return {
    '/queue': { pending: [], running: runs('running', running) },
    '/history': { history: [...runs('completed', finished), ...runs('failed', failed), ...runs('cancelled', interrupted, 'int', true)] },
  };
}

test.describe('the Runs status filters', () => {
  for (const language of ['en', 'es'] as const) {
    test(`form rows of three and two, or three and three, with counts of one to three digits (${language})`, async ({ editorHost, page, context }) => {
      if (language === 'es') await context.addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
      const sets = [
        { running: 1, finished: 4, failed: 3 },
        { running: 0, finished: 10, failed: 6 },
        { running: 12, finished: 100, failed: 8 },
        { running: 12, finished: 100, failed: 8, interrupted: 3 },
      ];
      for (const set of sets) {
        editorHost.api({ '/object_info': smallCatalog, ...feed(set) });
        await editorHost.open('/');
        await page.locator('.topbar .runs-button').click();
        const group = page.locator('.run-filters');
        await expect(group.locator('.run-filter.is-all .run-filter-count'))
          .toHaveText(String(set.running + set.finished + set.failed + (set.interrupted ?? 0)));
        for (const size of VIEWPORTS) {
          await resizeTo(page, size);
          const read = await group.evaluate(el => {
            const box = el.getBoundingClientRect();
            const chips = [...el.querySelectorAll('.run-filter')].map(chip => ({ box: chip.getBoundingClientRect(), cut: chip.scrollWidth > chip.clientWidth + 0.5 }));
            const tops = [...new Set(chips.map(chip => Math.round(chip.box.top)))].sort((a, b) => a - b);
            return {
              rows: tops.map(top => chips.filter(chip => Math.round(chip.box.top) === top).length),
              outside: chips.filter(chip => chip.box.left < box.left - 0.5 || chip.box.right > box.right + 0.5).length,
              cut: chips.filter(chip => chip.cut).length,
              overflows: el.scrollWidth > el.clientWidth,
            };
          });
          const where = `${JSON.stringify(set)} at ${size.width} (${language})`;
          expect(read.rows, where).toEqual(set.interrupted ? [3, 3] : [3, 2]);
          expect(read.outside, where).toBe(0);
          expect(read.cut, where).toBe(0);
          expect(read.overflows, where).toBe(false);
        }
        if (set.interrupted) await look(page, PKG, `4-run-filters-${language}`);
      }
    });
  }
});

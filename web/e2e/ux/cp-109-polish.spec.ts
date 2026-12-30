import type { Page } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { look, resizeTo, VIEWPORTS } from './look';

// The export dialog, the command palette, the theme cards and a first open:
// what a person sees in the first seconds with each of them.

const PKG = 'CP-109';

const smallCatalog = Object.fromEntries(
  ['input_file', 'text_preview', 'string_primitive', 'fastqc'].map(id => [id, catalog[id]]),
);
const FIVE_NODES = {
  version: '2.0', app: 'bionodulo', name: 'Polish', description: '', groups: [], edges: [],
  nodes: ['a', 'b', 'c', 'd', 'e'].map((id, i) => ({
    id, type: i === 2 ? 'fastqc' : 'string_primitive', position: [i * 300, 0], params: {},
  })),
};

async function openEditor(editorHost: EditorHost, page: Page, graph?: typeof FIVE_NODES) {
  if (!graph) {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open('/');
    return;
  }
  editorHost.api({
    '/object_info': smallCatalog,
    '/workflow_templates': { templates: [{ id: 'polish', name: 'Polish', filename: 'polish.json', description: '', category: 'Testing', tags: [], tools: [], node_count: graph.nodes.length }] },
    '/workflow_templates/polish.json': graph,
  });
  await editorHost.open('/?template=polish');
  await expect(page.locator('.react-flow__node')).toHaveCount(graph.nodes.length);
  await page.evaluate(() => document.fonts.ready);
}

async function openExport(page: Page) {
  await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
  await page.keyboard.press('Control+e');
  await expect(page.getByRole('dialog', { name: 'Export workflow' })).toBeVisible();
  // The dialog scales in for 150 ms.
  await page.waitForTimeout(400);
}

/** The panel, the picture's box and the box of an error, as laid out. */
async function panelNumbers(page: Page) {
  return page.evaluate(() => {
    const panel = document.getElementById('export-format-panel')!;
    const panelBox = panel.getBoundingClientRect();
    const bottoms = [...panel.children].map(child => child.getBoundingClientRect().bottom);
    const img = panel.querySelector<HTMLElement>('.export-image');
    const imgBox = img?.getBoundingClientRect();
    const imgStyle = img && getComputedStyle(img);
    const error = panel.querySelector('.export-placeholder-error, .export-error');
    return {
      resize: getComputedStyle(panel).resize,
      blankBelow: panelBox.bottom - Math.max(...bottoms),
      errorBorder: error && getComputedStyle(error).borderTopStyle,
      errorIsBox: error?.classList.contains('export-placeholder-error') ?? false,
      img: imgBox && imgStyle && {
        ratio: imgBox.width / imgBox.height,
        bottomGap: panelBox.bottom - imgBox.bottom,
        // From the row above the picture to the picture, and from the picture to the panel's edge.
        above: imgBox.top - panel.querySelector('.export-options')!.getBoundingClientRect().bottom - parseFloat(getComputedStyle(panel).rowGap),
        left: imgBox.left - panelBox.left,
        right: panelBox.left + panel.clientWidth - imgBox.right,
        panelHeight: panelBox.height,
        width: imgBox.width,
        panelWidth: panel.clientWidth,
        border: imgStyle.borderTopWidth,
        background: imgStyle.backgroundColor,
        checkerboard: imgStyle.backgroundImage !== 'none',
      },
    };
  });
}

test.describe('the export dialog', () => {
  test('centres the words of an empty workflow in its picture, and Download stays on', async ({ editorHost, page }) => {
    await openEditor(editorHost, page);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await openExport(page);
      await expect(page.locator('.export-image')).toBeVisible();
      // The words are the pixels that differ from the corner, inside the picture's own border.
      const offset = await page.evaluate(async () => {
        const image = new Image();
        image.src = document.querySelector<HTMLImageElement>('.export-image')!.src;
        await image.decode();
        const canvas = document.createElement('canvas');
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const draw = canvas.getContext('2d')!;
        draw.drawImage(image, 0, 0);
        const { data } = draw.getImageData(0, 0, canvas.width, canvas.height);
        let [x0, y0, x1, y1] = [canvas.width, canvas.height, -1, -1];
        for (let y = 4; y < canvas.height - 4; y++) {
          for (let x = 4; x < canvas.width - 4; x++) {
            const at = (y * canvas.width + x) * 4;
            if ([0, 1, 2].some(c => Math.abs(data[at + c] - data[c]) > 24)) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
          }
        }
        return { dx: (x0 + x1) / 2 - canvas.width / 2, dy: (y0 + y1) / 2 - canvas.height / 2, found: x1 >= 0 };
      });
      expect(offset.found, 'no words in the picture').toBe(true);
      expect(Math.abs(offset.dx), `horizontal offset at ${size.width}`).toBeLessThanOrEqual(2);
      expect(Math.abs(offset.dy), `vertical offset at ${size.width}`).toBeLessThanOrEqual(2);
      await expect(page.getByRole('button', { name: 'Download .png' })).toBeEnabled();
      if (size.width === 1440) await look(page, PKG, '1-export-empty');
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-content')).toHaveCount(0);
    }
  });

  test('shows a refusal in a bordered box without a resize grip, and a text keeps its grip', async ({ editorHost, page }) => {
    await openEditor(editorHost, page, FIVE_NODES);
    await page.route('**/api/workflow/export', route => route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: "Cannot export to CWL: unsupported node type for 'FastQC' (fastqc)." }),
    }));
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await openExport(page);
      await page.getByRole('tab', { name: 'CWL' }).click();
      await expect(page.getByRole('alert')).toContainText('Cannot export to CWL');
      const refused = await panelNumbers(page);
      expect(refused.resize).toBe('none');
      expect(refused.errorIsBox).toBe(true);
      expect(refused.errorBorder).toBe('solid');
      expect(refused.blankBelow, 'a blank area below the box').toBeLessThanOrEqual(1);
      if (size.width === 1440) await look(page, PKG, '2-export-refusal');

      await page.getByRole('tab', { name: 'JSON' }).click();
      await expect(page.locator('.export-text')).toBeVisible();
      expect((await panelNumbers(page)).resize).toBe('vertical');
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-content')).toHaveCount(0);
    }
  });

  test('shows the picture as one framed image of its own shape that fills the panel', async ({ editorHost, page }) => {
    await openEditor(editorHost, page, FIVE_NODES);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await openExport(page);
      await expect(page.locator('.export-image')).toBeVisible();
      for (const transparent of [false, true]) {
        await page.getByLabel('Transparent background').setChecked(transparent);
        await page.waitForTimeout(600);
        const { img } = await panelNumbers(page);
        const name = `${size.width} px, transparent ${transparent}`;
        expect(img, name).not.toBeNull();
        expect(Math.abs(img!.ratio - 1.6), `ratio ${img!.ratio} at ${name}`).toBeLessThanOrEqual(0.02);
        expect(Math.abs(img!.bottomGap), `bottom gap at ${name}`).toBeLessThanOrEqual(1);
        expect(img!.width).toBeLessThanOrEqual(img!.panelWidth + 0.5);
        expect(img!.border, `border at ${name}`).toBe('0px');
        expect(img!.checkerboard, `checkerboard at ${name}`).toBe(transparent);
        if (!transparent) expect(img!.background).toBe('rgba(0, 0, 0, 0)');
      }
      if (size.width === 1440) await look(page, PKG, '3-export-picture');
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-content')).toHaveCount(0);
    }
  });

  test('keeps the picture its shape, centred, when the panel is dragged tall', async ({ editorHost, page }) => {
    await page.setViewportSize({ width: 1000, height: 1300 });
    await openEditor(editorHost, page, FIVE_NODES);
    await openExport(page);
    await expect(page.locator('.export-image')).toBeVisible();
    // What the corner handle does; the panel's own limit still counts.
    await page.locator('#export-format-panel').evaluate(panel => { panel.style.height = '1000px'; });
    for (const transparent of [false, true]) {
      await page.getByLabel('Transparent background').setChecked(transparent);
      await page.waitForTimeout(600);
      const { img } = await panelNumbers(page);
      const name = `transparent ${transparent}: ${JSON.stringify(img)}`;
      expect(img!.panelHeight, name).toBeGreaterThan(900);
      expect(Math.abs(img!.ratio - 1.6), name).toBeLessThanOrEqual(0.02);
      expect(img!.width, name).toBeLessThanOrEqual(img!.panelWidth + 0.5);
      expect(img!.width, name).toBeGreaterThanOrEqual(img!.panelWidth - 1);
      expect(Math.abs(img!.above - img!.bottomGap), name).toBeLessThanOrEqual(1);
      expect(Math.abs(img!.left - img!.right), name).toBeLessThanOrEqual(1);
      // The pattern is the picture's own background, so it ends where the picture does.
      expect(img!.checkerboard, name).toBe(transparent);
    }
  });
});

test.describe('the command palette', () => {
  for (const [language, query, label] of [['en', 'reopen', 'Reopen closed tab'], ['es', 'reabrir', 'Reabrir pestaña cerrada']] as const) {
    test(`does not list List Operations for "${query}" and shows the whole description (${language})`, async ({ editorHost, page, context }) => {
      await context.addInitScript(lang => localStorage.setItem('bionodulo.language', lang), language);
      editorHost.api({ '/object_info': catalog });
      await editorHost.open('/');
      for (const size of VIEWPORTS) {
        await resizeTo(page, size);
        await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
        await page.keyboard.press('Control+k');
        await page.locator('.bn-ui-command-input').fill(query);
        await expect(page.locator('.bn-ui-command-item .bn-ui-command-label', { hasText: label })).toBeVisible();
        const labels = await page.locator('.bn-ui-command-item .bn-ui-command-label').allInnerTexts();
        expect(labels.filter(text => /List Operations/.test(text)), `rows at ${size.width}: ${labels}`).toEqual([]);
        const description = page.locator('.bn-ui-command-item', { hasText: label }).locator('.bn-ui-command-description');
        const fit = await description.evaluate(el => ({ scrollWidth: el.scrollWidth, clientWidth: el.clientWidth }));
        expect(fit.scrollWidth, `description cut at ${size.width}`).toBeLessThanOrEqual(fit.clientWidth);
        if (language === 'en' && size.width === 1440) await look(page, PKG, '4-palette-reopen');
        await page.keyboard.press('Escape');
        await expect(page.locator('.modal-content')).toHaveCount(0);
      }
    });
  }
});

type Rgb = [number, number, number];
const channel = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
const luminance = ([r, g, b]: Rgb) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
const contrast = (a: Rgb, b: Rgb) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
/** rgb(), rgba() (0-255) and color(srgb ...), what color-mix() computes to (0-1), as [r, g, b, alpha]. */
function rgbaOf(css: string): [number, number, number, number] {
  const srgb = /^color\(srgb\s+([^)]*)\)$/.exec(css);
  if (srgb) {
    const [channels, alpha] = srgb[1].split('/');
    const [r, g, b] = channels.trim().split(/\s+/).map(value => Math.round(Number(value) * 255));
    return [r, g, b, alpha === undefined ? 1 : Number(alpha)];
  }
  const parts = /rgba?\(([^)]+)\)/.exec(css)?.[1].split(/[ ,/]+/).filter(Boolean).map(Number) ?? [];
  return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1];
}

test.describe('the theme cards', () => {
  for (const palette of ['light', 'dark', 'contrast']) {
    test(`outline every swatch against its card in the ${palette} theme`, async ({ editorHost, page, context }) => {
      await context.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette);
      editorHost.api({ '/object_info': smallCatalog });
      await editorHost.open('/');
      await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
      await page.keyboard.press('Control+,');
      await page.locator('.settings-section-tabs').getByText('Appearance').first().click();
      await expect(page.locator('.palette-preview-card').first()).toBeVisible();
      const swatches = await page.evaluate(() => [...document.querySelectorAll('.palette-preview-card')].flatMap(card => {
        const cardColour = getComputedStyle(card).backgroundColor;
        return [...card.querySelectorAll('.palette-swatches i')].map(item => ({
          card: cardColour, fill: getComputedStyle(item).backgroundColor, border: getComputedStyle(item).borderTopColor,
        }));
      }));
      expect(swatches.length).toBeGreaterThanOrEqual(15);
      for (const swatch of swatches) {
        const card = rgbaOf(swatch.card).slice(0, 3) as Rgb;
        const fill = rgbaOf(swatch.fill);
        const border = rgbaOf(swatch.border);
        // The swatch's colour reaches under its border, so a see-through outline is mixed over the swatch.
        const edge = border.slice(0, 3).map((c, i) => c * border[3] + fill[i] * (1 - border[3])) as Rgb;
        expect(contrast(edge, card), `outline ${swatch.border} of ${swatch.fill} on the card ${swatch.card}`).toBeGreaterThanOrEqual(1.5);
      }
      if (palette === 'dark') {
        await page.locator('.palette-preview-list').scrollIntoViewIfNeeded();
        await look(page, PKG, '5-theme-cards-dark');
      }
    });
  }
});

interface Frame {
  mode: 'overlay' | 'docked' | null;
  inset: number;
  dock: { children: number; width: number; background: string } | null;
  cardLeft: number | null;
  modals: number[];
}

/** One snapshot of the page now, then one per animation frame for 1.5 s while `keys` are pressed. */
async function recordFrames(page: Page, keys: string): Promise<Frame[]> {
  await page.evaluate(`(() => {
    window.__frames = [];
    const start = performance.now();
    const snap = () => {
      const shell = document.querySelector('.app-shell');
      const dock = document.querySelector('.right-dock');
      const card = document.querySelector('.empty-canvas-card');
      window.__frames.push({
        mode: shell ? (shell.classList.contains('docks-overlay') ? 'overlay' : 'docked') : null,
        inset: shell ? parseFloat(shell.style.getPropertyValue('--right-panel-inset') || '0') || 0 : 0,
        dock: dock ? { children: dock.childElementCount, width: dock.getBoundingClientRect().width, background: getComputedStyle(dock).backgroundColor } : null,
        cardLeft: card ? Math.round(card.getBoundingClientRect().left * 10) / 10 : null,
        modals: [...document.querySelectorAll('.modal-content')].map(box => Math.round(box.getBoundingClientRect().width)),
      });
    };
    snap();
    const tick = () => { snap(); if (performance.now() - start < 1500) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  })()`);
  await page.keyboard.press(keys);
  await page.waitForTimeout(1700);
  return page.evaluate('window.__frames') as Promise<Frame[]>;
}

test.describe('the first open of a panel', () => {
  for (const [name, keys, module] of [
    ['Settings', 'Control+,', '/src/components/panels/SettingsPanel.tsx'],
    ['the template gallery', 'Control+3', '/src/components/panels/TemplatesPanel.tsx'],
  ] as const) {
    test(`shows ${name} whole, without a small Loading box first`, async ({ editorHost, page }) => {
      for (const size of VIEWPORTS) {
        editorHost.api({ '/object_info': smallCatalog });
        await editorHost.open('/');
        await resizeTo(page, size);
        // The code is in the browser before the panel is asked for, as on a fast connection:
        // the first open is still the first render, and nothing may be drawn before the dialog.
        await page.evaluate(`import(${JSON.stringify(module)})`);
        await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
        const frames = await recordFrames(page, keys);
        const sizes = frames.flatMap(frame => frame.modals);
        const final = Math.max(...frames.slice(-3).flatMap(frame => frame.modals));
        expect(final, `${name} did not open at ${size.width}`).toBeGreaterThan(0);
        expect(sizes.filter(width => width < 0.9 * final), `boxes narrower than the dialog at ${size.width}`).toEqual([]);
        await page.reload({ waitUntil: 'domcontentloaded' });
        await page.locator('#bn-boot').waitFor({ state: 'detached' });
      }
    });
  }

  test('says it is loading, with a Close, when the code does not arrive', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await page.route('**/src/components/panels/SettingsPanel.tsx*', () => { /* never answered */ });
    await editorHost.open('/');
    await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
    await page.keyboard.press('Control+,');
    await page.waitForTimeout(250);
    await expect(page.locator('.modal-content')).toHaveCount(0);
    const waiting = page.getByRole('dialog', { name: /^Loading Settings/ });
    await expect(waiting).toBeVisible({ timeout: 3000 });
    await page.keyboard.press('Escape');
    await expect(page.locator('.modal-content')).toHaveCount(0);
  });

  for (const [name, keys] of [['the Inspector', 'F4'], ['History', 'Control+Shift+`']] as const) {
    test(`draws the dock frame in the frame the start card moves aside for ${name}`, async ({ editorHost, page }) => {
      editorHost.api({ '/object_info': smallCatalog });
      await editorHost.open('/');
      await resizeTo(page, VIEWPORTS[1]);
      await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
      await expect(page.locator('.empty-canvas-card')).toBeVisible();
      const overlay = await recordFrames(page, keys);
      expect(overlay[0].mode).toBe('overlay');
      const insetAt = overlay.findIndex(frame => frame.inset > 0);
      expect(insetAt, 'the inset never changed').toBeGreaterThan(0);
      const first = overlay[insetAt];
      expect(first.dock, 'no right dock in the frame of the inset').not.toBeNull();
      expect(Math.abs(first.dock!.width - first.inset), 'dock width against the inset').toBeLessThanOrEqual(1);
      expect(rgbaOf(first.dock!.background)[3], 'the dock frame is see-through').toBe(1);
      expect(first.cardLeft).not.toBe(overlay[0].cardLeft);
      await look(page, PKG, `6-first-open-${keys === 'F4' ? 'inspector' : 'runs'}-1024`);

      // Beside the canvas nothing moves before the panel arrives.
      await page.keyboard.press('Escape');
      await page.reload({ waitUntil: 'domcontentloaded' });
      await page.locator('#bn-boot').waitFor({ state: 'detached' });
      await resizeTo(page, VIEWPORTS[0]);
      await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
      await expect(page.locator('.empty-canvas-card')).toBeVisible();
      const docked = await recordFrames(page, keys);
      expect(docked[0].mode).toBe('docked');
      expect([...new Set(docked.map(frame => frame.inset))]).toEqual([0]);
      const moved = docked.find((frame, index) => index > 0 && frame.cardLeft !== docked[0].cardLeft);
      if (moved) expect(moved.dock?.children, 'the card moved beside an empty dock').toBeGreaterThan(0);
    });
  }
});

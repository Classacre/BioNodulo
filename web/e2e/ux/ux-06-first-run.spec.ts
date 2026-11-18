import { existsSync, readdirSync, readFileSync } from 'node:fs';
import type { Locator, Page } from '@playwright/test';
import { expect, test } from '../fixtures';
import { expectInside, expectNoOverlap, expectTextNotClipped, look, VIEWPORTS } from './look';

const PKG = 'UX-06';

// The shipped templates, summarised the way the host's /workflow_templates
// does, so the gallery and the landing camera are checked on real content.
const TEMPLATES_DIR = new URL('../../../templates/', import.meta.url);
const UI_ONLY = new Set(['note', 'group']);
interface ShippedTemplate { summary: Record<string, unknown>; workflow: Record<string, unknown>; png: URL | null }
const shipped: ShippedTemplate[] = readdirSync(TEMPLATES_DIR).filter(file => file.endsWith('.json')).sort().map(file => {
  const workflow = JSON.parse(readFileSync(new URL(file, TEMPLATES_DIR), 'utf8')) as Record<string, unknown>;
  const nodes = (workflow.nodes ?? []) as Array<{ type: string; ui?: { title?: string } }>;
  const steps = nodes.filter(node => !UI_ONLY.has(node.type));
  const stem = file.replace(/\.json$/, '');
  const png = new URL(`${stem}.png`, TEMPLATES_DIR);
  return {
    workflow,
    png: existsSync(png) ? png : null,
    summary: {
      id: stem,
      filename: file,
      name: workflow.name ?? stem,
      description: workflow.description ?? '',
      category: workflow.category ?? 'Other',
      tags: workflow.tags ?? [],
      tools: workflow.tools ?? [...new Set(steps.map(node => node.type))].sort(),
      node_count: steps.length,
      preview_steps: steps.slice(0, 5).map(node => node.ui?.title || node.type.replace(/_/g, ' ')),
      thumbnail_url: existsSync(png) ? `/api/workflow_templates/${file}/thumbnail.png` : null,
    },
  };
});
const largest = shipped.reduce((best, item) =>
  ((item.workflow.nodes as unknown[]).length > (best.workflow.nodes as unknown[]).length ? item : best));

const templateRoutes = {
  '/workflow_templates': { templates: shipped.map(item => item.summary), count: shipped.length },
  ...Object.fromEntries(shipped.map(item => [`/workflow_templates/${item.summary.filename}`, item.workflow])),
};

const card = (page: Page) => page.locator('.empty-canvas-card');
const rows = (page: Page) => card(page).locator('.empty-canvas-row');
const pane = (page: Page) => page.locator('.react-flow__pane');
const nodes = (page: Page) => page.locator('.react-flow__node');
const viewportTransform = (page: Page) => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
const zoomOf = async (page: Page) => Number((await viewportTransform(page)).match(/scale\(([\d.]+)\)/)?.[1]);

async function boxOf(locator: Locator) {
  const box = await locator.boundingBox();
  expect(box, `${locator} is not rendered`).not.toBeNull();
  return box!;
}

/** The part of the canvas no docked side panel covers, in page pixels. */
async function openCanvas(page: Page) {
  const box = await boxOf(page.locator('.main-canvas'));
  const insets = await page.locator('.app-shell').evaluate(el => {
    const style = getComputedStyle(el);
    return {
      left: parseFloat(style.getPropertyValue('--left-panel-inset')) || 0,
      right: parseFloat(style.getPropertyValue('--right-panel-inset')) || 0,
    };
  });
  return { x: box.x + insets.left, y: box.y, width: box.width - insets.left - insets.right, height: box.height };
}

async function expectCardCentred(page: Page) {
  const area = await openCanvas(page);
  const box = await boxOf(card(page));
  expect(Math.abs(box.x + box.width / 2 - (area.x + area.width / 2)), 'card centred across the open canvas').toBeLessThanOrEqual(1);
  expect(Math.abs(box.y + box.height / 2 - (area.y + area.height / 2)), 'card centred down the open canvas').toBeLessThanOrEqual(1);
}

test.beforeEach(async ({ editorHost, page }) => {
  editorHost.api(templateRoutes);
  editorHost.beforeLoad(async () => {
    await page.route('**/api/workflow_templates/*/thumbnail.png', async route => {
      const file = new URL(route.request().url()).pathname.split('/').at(-2) ?? '';
      const png = shipped.find(item => item.summary.filename === file)?.png;
      if (png) await route.fulfill({ status: 200, contentType: 'image/png', body: readFileSync(png) });
      else await route.fulfill({ status: 404 });
    });
  });
});

test('a fresh profile opens on the canvas with the start card, not a dialog', async ({ editorHost, page }) => {
  await editorHost.open();
  // A dialog opened in the first moment stays: no startup code replaces it.
  await page.keyboard.press('Shift+?');
  const sheet = page.getByRole('dialog', { name: 'Keyboard shortcuts' });
  await expect(sheet).toBeVisible();
  await page.waitForTimeout(1000);
  await expect(sheet).toBeVisible();
  await expect(page.locator('.getting-started-modal')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(sheet).toHaveCount(0);

  await expect(page.getByRole('region', { name: 'Getting started' })).toBeVisible();
  await expect(card(page).getByRole('heading', { name: 'Start a workflow' })).toBeVisible();
  await expect(rows(page)).toHaveCount(3);
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    await expectCardCentred(page);
    const boxes = await Promise.all((await rows(page).all()).map(boxOf));
    for (const box of boxes) {
      expect(Math.abs(box.width - boxes[0].width), 'rows of equal width').toBeLessThanOrEqual(0.5);
      expect(Math.abs(box.x - boxes[0].x), 'rows share a left edge').toBeLessThanOrEqual(0.5);
    }
    const keys = await Promise.all((await card(page).locator('.empty-canvas-row-key').all()).map(boxOf));
    expect(keys.length).toBe(2);
    for (const key of keys) {
      expect(Math.abs(key.x + key.width - (keys[0].x + keys[0].width)), 'shortcuts aligned right').toBeLessThanOrEqual(0.5);
    }
    for (const row of await rows(page).all()) await expectInside(row, card(page));
    await expectTextNotClipped(card(page).locator('.empty-canvas-hints'));
    await expectNoOverlap(card(page), page.locator('.react-flow__minimap'));
    await expectNoOverlap(card(page), page.locator('.react-flow__controls'));
  }
  await look(page, PKG, '1-first-load');

  // With a docked panel open the card centres in what is left of the canvas.
  await page.keyboard.press('Control+1');
  await expect(page.locator('.rail-panel-wrap')).toBeVisible();
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    await expectCardCentred(page);
    await expectNoOverlap(card(page), page.locator('.rail-panel-wrap'));
  }
  await look(page, PKG, '1-first-load-left-panel');
});

test('each start works; the card leaves with the first node and returns with the last one gone', async ({ editorHost, page }) => {
  await editorHost.open();
  await card(page).getByRole('button', { name: /Start from a template/ }).click();
  await expect(page.getByRole('dialog', { name: 'Templates' })).toBeVisible();
  await page.keyboard.press('Escape');

  await card(page).getByRole('button', { name: /Open a workflow file/ }).click();
  await expect(page.getByRole('dialog', { name: /Import/ })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: /Import/ })).toHaveCount(0);

  // Double-clicking the card's text still reaches the canvas.
  const title = await boxOf(card(page).getByRole('heading', { name: 'Start a workflow' }));
  await page.mouse.dblclick(title.x + 8, title.y + title.height / 2);
  await expect(page.getByRole('dialog', { name: 'Add node' })).toBeVisible();
  await page.keyboard.press('Escape');

  await card(page).getByRole('button', { name: /Add a node/ }).click();
  const search = page.getByRole('combobox', { name: 'Search for a node to add' });
  await expect(search).toBeFocused();
  await page.keyboard.type('string');
  await expect(page.getByRole('dialog', { name: 'Add node' }).getByRole('option').first()).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(nodes(page)).toHaveCount(1);
  await expect(card(page)).toHaveCount(0);

  await nodes(page).first().click();
  await page.keyboard.press('Delete');
  await expect(nodes(page)).toHaveCount(0);
  await expect(card(page)).toBeVisible();
});

test('Help opens a menu; ? opens the shortcut sheet with the mouse and touchpad gestures', async ({ editorHost, page }) => {
  await editorHost.open();
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    await page.locator('nav.left-rail').getByRole('button', { name: 'Help' }).click();
    const menu = page.getByRole('menu', { name: 'Help' });
    await expect(menu.getByRole('menuitem')).toHaveText([
      /^Welcome/, /^Keyboard shortcuts/, /^Documentation/, /^Release notes/, /^Report a problem/,
    ]);
    const box = await boxOf(menu);
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(size.width);
    expect(box.y + box.height).toBeLessThanOrEqual(size.height);
    await page.screenshot({ path: `test-results/ux/${PKG}/2-help-menu-${size.width}x${size.height}.png` });
    await page.keyboard.press('Escape');
    await expect(menu).toHaveCount(0);
  }

  await page.locator('.react-flow__pane').click({ position: { x: 20, y: 20 } });
  await page.keyboard.press('Shift+?');
  const sheet = page.getByRole('dialog', { name: 'Keyboard shortcuts' });
  await expect(sheet).toBeVisible();
  const gestures = sheet.locator('.bn-ui-gesture-section');
  await gestures.scrollIntoViewIfNeeded();
  await expect(gestures.locator('.bn-ui-shortcut-section-title')).toHaveText('Mouse and touchpad');
  await expect(gestures.locator('.bn-ui-gesture-row')).toHaveCount(8);
  await look(page, PKG, '2-shortcut-sheet-gestures');
  await page.keyboard.press('Escape');

  // Not while typing in a field.
  await page.keyboard.press('Control+2');
  await expect(page.locator('input[placeholder="Search nodes..."]')).toBeFocused();
  await page.keyboard.type('?');
  await expect(sheet).toHaveCount(0);
  await expect(page.locator('input[placeholder="Search nodes..."]')).toHaveValue('?');
});

test('Help > Welcome is one page with no network request', async ({ editorHost, page }) => {
  const requested: string[] = [];
  page.on('request', request => requested.push(request.url()));
  await editorHost.open();
  await page.locator('nav.left-rail').getByRole('button', { name: 'Help' }).click();
  await page.getByRole('menuitem', { name: /Welcome/ }).click();
  const dialog = page.getByRole('dialog', { name: 'Welcome to BioNodulo' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Close' })).toBeFocused();
  await expect(dialog.getByRole('tab')).toHaveCount(0);
  await expect(dialog).not.toContainText("What's New");
  await expect(dialog.getByRole('listitem')).toHaveCount(4);
  await expect(dialog.getByRole('button', { name: /opens in your browser/ })).toHaveCount(3);
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    const box = await boxOf(dialog);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.y + box.height).toBeLessThanOrEqual(size.height);
    for (const item of await dialog.getByRole('listitem').all()) await expectInside(item, dialog);
    await expectTextNotClipped(dialog.getByRole('combobox', { name: 'Language' }));
  }
  await look(page, PKG, '3-welcome');
  expect(requested.filter(url => url.includes('api.github.com'))).toEqual([]);
});

test('the gallery lists the templates that need nothing first and says what the others need', async ({ editorHost, page }) => {
  await editorHost.open();
  await page.keyboard.press('Control+3');
  const gallery = page.getByRole('dialog', { name: 'Templates' });
  await expect(gallery.locator('.template-card').first()).toBeVisible();
  const cards = gallery.locator('.template-card');
  await expect(cards).toHaveCount(shipped.length);
  await expect(gallery.locator('.template-needs')).toHaveCount(shipped.length);
  for (const line of await gallery.locator('.template-needs').allTextContents()) {
    expect(line).toMatch(/^(Built-in nodes only|Needs \S.*)$/);
  }
  const headings = await gallery.locator('.template-section-title').allTextContents();
  expect(headings[0]).toBe('Start here');
  const startHere = gallery.getByRole('region', { name: 'Start here' });
  for (const line of await startHere.locator('.template-needs').allTextContents()) expect(line).toBe('Built-in nodes only');
  // Tags read as names: no node id such as bp_blast.
  for (const tag of await gallery.locator('.template-tag:not(.template-tag-muted):not(.template-tag-used)').allTextContents()) {
    expect(tag).not.toMatch(/_/);
  }
  for (const needs of (await gallery.locator('.template-needs').all()).slice(0, 4)) await expectTextNotClipped(needs);
  await look(page, PKG, '4-templates-gallery');
});

test('the largest template opens on its note at a readable zoom', async ({ editorHost, page }) => {
  await editorHost.open();
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    await page.keyboard.press('Control+3');
    const gallery = page.getByRole('dialog', { name: 'Templates' });
    await gallery.getByRole('textbox', { name: 'Search templates' }).fill(String(largest.summary.name));
    await gallery.getByRole('button', { name: String(largest.summary.name), exact: true }).click();
    await expect(gallery).toHaveCount(0);
    await expect(nodes(page).first()).toBeVisible();
    await page.waitForTimeout(500);
    const notes = page.locator('.react-flow__node').filter({ has: page.locator('.bio-node-note-body') });
    await expect(notes.first()).toBeVisible();
    expect(await zoomOf(page)).toBeGreaterThanOrEqual(0.75);
    // The note the template opens on is the one at its top-left: wholly on screen.
    const area = await openCanvas(page);
    const onScreen = [];
    for (const note of await notes.all()) {
      const box = await note.boundingBox();
      if (box && box.x >= area.x && box.y >= area.y && box.x + box.width <= area.x + area.width && box.y + box.height <= area.y + area.height) {
        onScreen.push(box);
      }
    }
    expect(onScreen.length, 'a note is wholly visible').toBeGreaterThan(0);
    await page.screenshot({ path: `test-results/ux/${PKG}/5-template-landed-${size.width}x${size.height}.png` });
  }
});

test('?template= opens that template in a new tab and leaves the address bar clean', async ({ editorHost, page }) => {
  await editorHost.open('/?template=fastq_qc_pipeline');
  await expect(page.locator('.workflow-tabs .wf-tab.active')).toContainText('FASTQ QC');
  await expect(nodes(page).first()).toBeVisible();
  await expect.poll(() => new URL(page.url()).search).toBe('');
  expect(await zoomOf(page)).toBeGreaterThanOrEqual(0.75);
  await expect(card(page)).toHaveCount(0);
});

test('?template= with an unknown id warns and opens the gallery', async ({ editorHost, page }) => {
  await editorHost.open('/?template=nope');
  await expect(page.getByText('Template nope was not found')).toBeVisible();
  await expect(page.getByRole('dialog', { name: 'Templates' })).toBeVisible();
  await expect.poll(() => new URL(page.url()).search).toBe('');
});

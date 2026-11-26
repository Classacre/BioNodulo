import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page } from '@playwright/test';
import { flatten, loadEnglish, loadLocale } from '../../scripts/i18n-lint.mjs';
import { expect, test } from '../fixtures';
import { expectInside, expectNoOverlap, expectTextNotClipped, look, resizeTo, VIEWPORTS } from './look';

const PKG = 'UX-06';
const OUT = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));

/** A screenshot of a state at the current window size, for a person to look at. */
async function shoot(page: Page, state: string) {
  const size = page.viewportSize()!;
  await page.screenshot({ path: `${OUT}${state}-${size.width}x${size.height}.png` });
}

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
    await resizeTo(page, size);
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
    // There is nothing to map yet: an empty canvas draws no minimap.
    await expect(page.locator('.react-flow__minimap')).toHaveCount(0);
    await expectNoOverlap(card(page), page.locator('.react-flow__controls'));
  }
  await look(page, PKG, '1-first-load');

  // With a docked panel open the card centres in what is left of the canvas.
  await page.keyboard.press('Control+1');
  await expect(page.locator('.rail-panel-wrap')).toBeVisible();
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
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

  await nodes(page).first().locator('.bio-node-title').click();
  await page.keyboard.press('Delete');
  await expect(nodes(page)).toHaveCount(0);
  await expect(card(page)).toBeVisible();
});

// Label and how-to of each row of the "Mouse and touchpad" section (the default
// scroll setting pans on scroll).
const EXPECTED_GESTURES: ReadonlyArray<readonly [string, string]> = [
  ['Pan the canvas', 'Scroll, middle-drag or Space+drag'],
  ['Zoom', 'Ctrl+scroll or pinch'],
  ['Select several nodes', 'Drag on empty canvas'],
  ['Add to the selection', 'Shift+click, Ctrl+click or Cmd+click'],
  ['Add a node', 'Double-click empty canvas'],
  ['Add a node and connect it', 'Drag a link from a port into empty space'],
  ['Move the selected nodes', 'Arrow keys'],
  ['Duplicate the selection', 'Alt+drag a selected node'],
  ['Rename a node or group', 'Double-click its title'],
  ['Go to the next field of a node', 'Tab (Shift+Tab goes back)'],
  ['Finish editing a field', 'Enter (Escape puts it back)'],
];

test('Help opens a menu; ? opens the shortcut sheet with the mouse and touchpad gestures', async ({ editorHost, page }) => {
  await editorHost.open();
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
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
    await shoot(page, '2-help-menu');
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
  // Rows are checked by name so that a new gesture does not fail the spec,
  // while a missing or emptied row still does.
  const gestureRows = gestures.locator('.bn-ui-gesture-row');
  for (const [label, how] of EXPECTED_GESTURES) {
    const row = gestureRows.filter({ has: page.locator('.bn-ui-shortcut-label', { hasText: new RegExp(`^${label}$`) }) });
    await expect(row, label).toHaveCount(1);
    await expect(row.locator('.bn-ui-gesture-how'), label).toHaveText(how);
  }
  expect(await gestureRows.count()).toBeGreaterThanOrEqual(EXPECTED_GESTURES.length);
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
    await resizeTo(page, size);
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

/** The note `title` of the open template, once the camera has landed with it wholly on the open canvas. */
async function expectLandedOnNote(page: Page, title: string) {
  const note = nodes(page).filter({ has: page.locator('.bio-node-note-body') }).filter({ hasText: title }).first();
  await expect(note).toBeVisible();
  await expect.poll(async () => {
    const [box, area, zoom] = [await note.boundingBox(), await openCanvas(page), await zoomOf(page)];
    if (!box) return 'not drawn';
    const inside = box.x >= area.x && box.y >= area.y
      && box.x + box.width <= area.x + area.width && box.y + box.height <= area.y + area.height;
    return inside && zoom >= 0.75 ? 'readable' : `zoom ${zoom}, note ${JSON.stringify(box)} in ${JSON.stringify(area)}`;
  }).toBe('readable');
}

async function loadFromGallery(page: Page, name: string) {
  await page.keyboard.press('Control+3');
  const gallery = page.getByRole('dialog', { name: 'Templates' });
  await gallery.getByRole('textbox', { name: 'Search templates' }).fill(name);
  await gallery.getByRole('button', { name, exact: true }).click();
  await expect(gallery).toHaveCount(0);
}

// The largest template that has a "Notes" node (the others put theirs at the top left too).
const largestWithNotes = shipped
  .filter(item => (item.workflow.nodes as Array<{ type: string; ui?: { title?: string } }>)
    .some(node => node.type === 'note' && node.ui?.title === 'Notes'))
  .reduce((best, item) => ((item.workflow.nodes as unknown[]).length > (best.workflow.nodes as unknown[]).length ? item : best));

test('a large template opens on its Notes node, readable', async ({ editorHost, page }) => {
  await editorHost.open();
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await loadFromGallery(page, String(largestWithNotes.summary.name));
    await expectLandedOnNote(page, 'Notes');
    await shoot(page, '5-template-landed');
  }
});

test('the largest template opens on its overview note at 0.75', async ({ editorHost, page }) => {
  await editorHost.open();
  // Its eleven notes include one taller than a 700 px window shows at 0.75:
  // the large window shows it whole, the small one from its top-left corner.
  await resizeTo(page, VIEWPORTS[0]);
  await loadFromGallery(page, String(largest.summary.name));
  await expectLandedOnNote(page, 'Phase Map');
  await shoot(page, '5-largest-landed');

  await resizeTo(page, VIEWPORTS[1]);
  await loadFromGallery(page, String(largest.summary.name));
  const note = nodes(page).filter({ has: page.locator('.bio-node-note-body') }).filter({ hasText: 'Phase Map' }).first();
  await expect.poll(async () => {
    const [box, area] = [await note.boundingBox(), await openCanvas(page)];
    return box ? [Math.round(box.x - area.x), Math.round(box.y - area.y), await zoomOf(page)] : null;
  }).toEqual([24, 24, 0.75]);
  await shoot(page, '5-largest-landed');
});

test('?template= opens that template in the blank tab the editor started with and leaves the address bar clean', async ({ editorHost, page }) => {
  await editorHost.open('/?template=fastq_qc_pipeline');
  await expect(page.locator('.workflow-tabs .wf-tab.active')).toContainText('FASTQ QC');
  // Nothing was there to keep, so no empty tab is left beside it, and the template has nothing unsaved.
  await expect(page.locator('.workflow-tabs .wf-tab:not(.wf-tab-scroll):not(.wf-tab-add)')).toHaveCount(1);
  await expect(page.locator('.workflow-tabs .wf-tab-dirty')).toHaveCount(0);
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

// The English strings of surfaces that load on first use come with those
// surfaces (src/i18n/locales/en-surfaces/). A string that is not there when its
// surface renders shows as its key, which is what i18next prints for a key it
// cannot find: every English key, and the base of each plural, is looked for in
// the visible text and the labels.
const english = loadEnglish().all as Map<string, string>;
const spanish = flatten(loadLocale(fileURLToPath(new URL('../../src/i18n/locales/es.ts', import.meta.url)))) as Map<string, string>;
const KEYS = new Set([...english.keys()].flatMap(key => [key, key.replace(/_(zero|one|two|few|many|other)$/, '')]));

async function shownKeys(page: Page): Promise<string[]> {
  const texts = await page.evaluate(() => {
    const out = [document.body.innerText];
    for (const element of document.querySelectorAll('[aria-label], [title], [placeholder]')) {
      for (const name of ['aria-label', 'title', 'placeholder']) out.push(element.getAttribute(name) ?? '');
    }
    return out;
  });
  const tokens = texts.flatMap(text => text.match(/[A-Za-z][\w-]*(?:\.[\w-]+)+/g) ?? []);
  return [...new Set(tokens.filter(token => KEYS.has(token)))];
}

async function expectNoKeyText(page: Page, where: string) {
  // Long enough for a surface's chunk to arrive from the dev server and render.
  await page.waitForTimeout(400);
  expect(await shownKeys(page), where).toEqual([]);
}

// What the application menu opens, by section: the dialogs, Settings and the panels.
const MENU_SURFACES: ReadonlyArray<readonly [string, string]> = [
  ['appMenu.file', 'topbar.openWorkflow'],
  ['appMenu.file', 'commandPalette.commands.workflow.import'],
  ['appMenu.file', 'commandPalette.commands.workflow.export'],
  ['appMenu.file', 'commandPalette.commands.settings.toggle'],
  ['appMenu.view', 'commandPalette.commands.rail.workspace'],
  ['appMenu.view', 'commandPalette.commands.rail.nodes'],
  ['appMenu.view', 'commandPalette.commands.rail.templates'],
  ['appMenu.view', 'commandPalette.commands.rail.environment'],
  ['appMenu.view', 'commandPalette.commands.rail.runtimeArtifacts'],
  ['appMenu.view', 'commandPalette.commands.rail.compute'],
  ['appMenu.view', 'commandPalette.commands.console.toggle'],
  ['appMenu.view', 'commandPalette.commands.runs.toggle'],
  ['appMenu.view', 'commandPalette.commands.ai.open'],
  ['appMenu.view', 'commandPalette.commands.inspector.toggle'],
  ['appMenu.view', 'commandPalette.commands.issues.toggle'],
  ['appMenu.run', 'commandPalette.commands.workflow.batchSheet'],
  ['appMenu.run', 'commandPalette.commands.workflow.doctor'],
  ['appMenu.help', 'commandPalette.commands.help.gettingStarted'],
  ['appMenu.help', 'commandPalette.commands.help.shortcuts'],
];

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

for (const [language, strings] of [['en', english], ['es', spanish]] as const) {
  test(`${language}: no text shows as its key at start, in a rail panel, a dialog of the application menu or Settings`, async ({ context, editorHost, page }) => {
    test.setTimeout(120_000);
    // After the fixture's own script, which starts every spec in English.
    if (language === 'es') await context.addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
    await editorHost.open();
    await expect(page.locator('.app-menu-button')).toHaveAttribute('aria-label', strings.get('appMenu.label')!);
    await expectNoKeyText(page, 'start');

    const rail = page.locator('nav.left-rail button[aria-pressed]');
    const railCount = await rail.count();
    expect(railCount).toBeGreaterThan(4);
    for (let index = 0; index < railCount; index += 1) {
      const button = rail.nth(index);
      const name = await button.getAttribute('aria-label');
      await button.click();
      await expectNoKeyText(page, `rail panel ${name}`);
      // A dialog-framed panel closes with Escape, a docked one with its button.
      await page.keyboard.press('Escape');
      if (await button.getAttribute('aria-pressed') === 'true') await button.click();
      await expect(button).toHaveAttribute('aria-pressed', 'false');
    }

    // A selected node, so the Inspector and the run surfaces have something to show.
    await card(page).getByRole('button', { name: new RegExp(escapeRegExp(strings.get('emptyCanvas.addNode')!)) }).click();
    await page.keyboard.type('string');
    await expect(page.getByRole('dialog').getByRole('option').first()).toBeVisible();
    await page.keyboard.press('Enter');
    await expect(nodes(page)).toHaveCount(1);
    await expectNoKeyText(page, 'a node on the canvas');

    const skipped: string[] = [];
    for (const [section, item] of MENU_SURFACES) {
      await page.locator('.app-menu-button').click();
      const menu = page.getByRole('menu', { name: strings.get('appMenu.label') });
      await menu.getByRole('menuitem', { name: strings.get(section), exact: true }).hover();
      const name = new RegExp(`^${escapeRegExp(strings.get(item)!)}`);
      // A toggle (the Inspector) is a checkbox row.
      const row = page.getByRole('menuitem', { name }).or(page.getByRole('menuitemcheckbox', { name }));
      // A row this host hides is skipped (and listed below).
      if (await row.count() === 0 || await row.isDisabled()) {
        await page.keyboard.press('Escape');
        await page.keyboard.press('Escape');
        skipped.push(item);
        continue;
      }
      await row.click();
      await expectNoKeyText(page, `${section} > ${item}`);
      await page.keyboard.press('Escape');
      await page.keyboard.press('Escape');
    }
    // Open a workflow is a hosted-editor command, Cloud compute a hosted panel.
    expect(skipped).toEqual(['topbar.openWorkflow', 'commandPalette.commands.rail.compute']);
  });
}

import type { Page } from '@playwright/test';
import { expect, test } from '../fixtures';
import { libraryResult } from '../libraryResult';
import { expectContrast, expectInside, expectNoOverlap, expectTextNotClipped, look } from './look';

const PKG = 'UX-04';

// The fixture serves the whole shipped catalogue, so the ranking is tested on
// the 1,370 real nodes, where "string" used to list Biostrings Stats first.
const searchBox = (page: Page) => page.getByRole('combobox', { name: 'Search nodes' });
const panel = (page: Page) => page.locator('.rail-panel-wrap');
const options = (page: Page) => panel(page).getByRole('option');

async function openNodes(page: Page) {
  await page.keyboard.press('Control+2');
  await expect(searchBox(page)).toBeFocused();
}

async function search(page: Page, query: string) {
  await searchBox(page).fill(query);
  await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
}

test.beforeEach(async ({ editorHost }) => {
  await editorHost.open();
});

test('the Nodes panel lists the node named by the query first, marks the letters, and Enter adds it', async ({ page }) => {
  await openNodes(page);
  await search(page, 'string');

  const first = options(page).first();
  await expect(first).toHaveAccessibleName('String');
  await expect(first).toHaveAttribute('aria-selected', 'true');
  await expect(first.locator('mark')).toHaveText('String');
  await expect(panel(page).locator('.node-category-toggle')).toHaveCount(0);
  await expect(panel(page).locator('.node-search-summary')).toContainText('matches');
  const names = await options(page).evaluateAll(rows => rows.slice(0, 5).map(row => row.querySelector('.node-search-result-title')?.textContent));
  expect(names).toEqual(['String', 'STRING DB', 'StringTie', 'String Format', 'String Operations']);

  await expectContrast(first.locator('mark'), 4.5);
  for (const part of ['.node-search-result-title', '.node-search-result-desc', '.node-search-result-category']) {
    await expectInside(first.locator(part), first);
  }
  await expectTextNotClipped(first.locator('.node-search-result-title'));
  await expectNoOverlap(page.locator('.node-library-results'), page.locator('.node-library-footer'));
  await expectInside(page.locator('.node-library-footer'), panel(page));
  await look(page, PKG, 'nodes-query-string');

  await searchBox(page).press('Enter');
  await expect(page.locator('.bio-node[data-node-id^="string_primitive_"]')).toHaveCount(1);

  await search(page, 'debug');
  await expect(options(page).first()).toHaveAccessibleName('Debug');
  await searchBox(page).press('Enter');
  await expect(page.locator('.bio-node[data-node-id^="debug_"]')).toHaveCount(1);
});

test('typing straight after the first Ctrl+2 of a session reaches the search box', async ({ page }) => {
  // The panel's code loads on first use; nothing waits for it here.
  await page.keyboard.press('Control+2');
  await page.keyboard.type('debug');
  await expect(searchBox(page)).toHaveValue('debug');
  await expect(searchBox(page)).toBeFocused();
  await expect(options(page).first()).toHaveAccessibleName('Debug');
  await searchBox(page).press('Enter');
  await expect(page.locator('.bio-node[data-node-id^="debug_"]')).toHaveCount(1);
});

test('without a query the panel shows the tabs, and Browse more opens Tool Atlas and the registry', async ({ page }) => {
  await openNodes(page);
  // The narrowest the panel goes.
  await panel(page).locator('.rail-panel-resizer').focus();
  await page.keyboard.press('Home');
  await expect(panel(page)).toHaveJSProperty('offsetWidth', 280);

  const body = panel(page).locator('.rail-panel-body');
  await expect(body.locator('> :first-child')).toHaveClass(/node-library-searchbar/);
  await expect(searchBox(page)).toHaveAttribute('placeholder', 'Search nodes...');
  const tabs = panel(page).getByRole('tab');
  await expect(tabs).toHaveText(['All', 'Favourites', 'Recent']);
  const tops = await tabs.evaluateAll(elements => elements.map(element => element.getBoundingClientRect().top));
  expect(new Set(tops).size).toBe(1);
  const browse = panel(page).getByRole('button', { name: 'Browse more' });
  await expectInside(browse, body);
  await expectTextNotClipped(browse);
  await expectNoOverlap(browse, searchBox(page));
  await expect(panel(page)).not.toContainText('reference definitions');
  await expect(panel(page).locator('.node-library-footer')).toContainText('nodes available');
  await look(page, PKG, 'nodes-browse-280');

  await tabs.nth(2).click();
  await expect(panel(page).getByText('Nodes you add show up here.')).toBeVisible();
  await tabs.first().click();

  await browse.click();
  const menu = page.getByRole('menu');
  await expect(menu.getByRole('menuitem')).toHaveText(['Tool Atlas', /^bio\.tools registry · 34,248 reference definitions$/]);
  await expect(menu.getByRole('menuitem').first()).toBeFocused();
  await look(page, PKG, 'browse-more-menu');

  await menu.getByRole('menuitem', { name: 'Tool Atlas' }).click();
  const atlas = page.getByRole('dialog', { name: 'Tool Atlas' });
  await expect(atlas).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(atlas).not.toBeVisible();
  await expect(browse).toBeFocused();

  await browse.click();
  await page.getByRole('menuitem', { name: /^bio\.tools registry/ }).click();
  await expect(page.locator('.biotools-registry-panel')).toBeVisible();
  await page.getByRole('button', { name: 'Back to nodes' }).click();
  await expect(searchBox(page)).toBeFocused();

  // A second press on the button closes the menu instead of reopening it.
  await browse.click();
  await expect(page.getByRole('menu')).toBeVisible();
  await browse.click();
  await expect(page.getByRole('menu')).toHaveCount(0);
});

test('the palette lists String first, one title and one description line per row, and "theme" finds every palette', async ({ page }) => {
  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await palette.getByRole('textbox', { name: 'Search commands' }).fill('string');

  const rows = palette.getByRole('option');
  await expect(rows.first().locator('.bn-ui-command-label')).toHaveText('Add String');
  // Every row is the same height: a title line over a description line, each
  // cut with an ellipsis rather than wrapped.
  const shapes = await rows.evaluateAll(elements => elements.map(element => {
    const label = element.querySelector('.bn-ui-command-label')!.getBoundingClientRect();
    const description = element.querySelector('.bn-ui-command-description')?.getBoundingClientRect();
    return {
      height: Math.round(element.getBoundingClientRect().height),
      descriptionBelow: description ? description.top >= label.bottom - 0.5 : true,
    };
  }));
  expect(shapes.length).toBeGreaterThan(5);
  expect(new Set(shapes.filter(shape => shape.height > 0).map(shape => shape.height)).size).toBe(1);
  expect(shapes.every(shape => shape.descriptionBelow)).toBe(true);
  expect(shapes[0].height).toBeLessThanOrEqual(56);
  await look(page, PKG, 'palette-string');

  await page.keyboard.press('Enter');
  await expect(palette).toHaveCount(0);
  await expect(page.locator('.bio-node[data-node-id^="string_primitive_"]')).toHaveCount(1);

  await page.keyboard.press('Control+K');
  await palette.getByRole('textbox', { name: 'Search commands' }).fill('theme');
  for (const name of ['Light', 'Dark', 'Fluorescence', 'BioNodulo', 'Clinical', 'Field Station', 'High Contrast']) {
    await expect(palette.locator('.bn-ui-command-label', { hasText: new RegExp(`^Use ${name} theme$`) })).toHaveCount(1);
  }
  await expect(rows.first().locator('.bn-ui-command-label')).toHaveText(/^Use .+ theme$/);
  await look(page, PKG, 'palette-theme');

  await palette.getByRole('textbox', { name: 'Search commands' }).fill('zzqqxx');
  await expect(palette.getByText('No commands or nodes match')).toBeVisible();
});

test('Enter on a command word runs the command, and the Nodes panel finds a category, words in any order and a swapped-letter typo', async ({ page }) => {
  // An empty canvas draws no minimap: the command is seen in the setting it flips.
  const minimapOn = () => page.evaluate(() => JSON.parse(localStorage.getItem('bionodulo.settings') ?? '{}')['bionodulo.showMinimap'] !== false);
  expect(await minimapOn()).toBe(true);
  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await palette.getByRole('textbox', { name: 'Search commands' }).fill('minimap');
  // Minimap2 Align is listed too, after the command.
  await expect(palette.getByRole('option').first().locator('.bn-ui-command-label')).toHaveText('Minimap');
  await expect(palette.locator('.bn-ui-command-label', { hasText: 'Add Minimap2 Align' })).toHaveCount(1);
  await look(page, 'CP-13', 'palette-minimap');
  await page.keyboard.press('Enter');
  await expect(palette).toHaveCount(0);
  await expect.poll(minimapOn).toBe(false);
  await expect(page.locator('.bio-node')).toHaveCount(0);

  await openNodes(page);
  const place = async (query: string, id: string) => {
    await search(page, query);
    return Number(await (await libraryResult(page, id)).getAttribute('aria-posinset'));
  };
  expect(await place('alignment', 'bwa_mem')).toBeLessThanOrEqual(35);
  expect(await place('alignment', 'bowtie2_align')).toBeLessThanOrEqual(30);
  await searchBox(page).press('Home');
  await expect(options(page).first()).toHaveAttribute('aria-posinset', '1');
  await look(page, 'CP-13', 'nodes-alignment');
  expect(await place('bam index', 'samtools_index')).toBeLessThanOrEqual(9);
  await look(page, 'CP-13', 'nodes-bam-index');
  expect(await place('index bam', 'samtools_index')).toBeLessThanOrEqual(31);
  expect(await place('load fastq', 'input_fastq')).toBe(1);
  expect(await place('fatsqc', 'fastqc')).toBe(1);
  expect(await place('haplotype caller', 'gatk_haplotype_caller')).toBe(1);

  // An option holds no control; the star is reached by Ctrl+D from the search box.
  const focusable = await panel(page).getByRole('listbox').evaluate(list => (
    list.querySelectorAll('[role="option"] :is(button, a[href], input, select, textarea, [tabindex])').length
  ));
  expect(focusable).toBe(0);
  await searchBox(page).press('Control+d');
  await expect(options(page).first().locator('.node-bookmark-toggle')).toHaveClass(/is-on/);
});

import type { Page } from '@playwright/test';
import { catalog, expect, test } from './fixtures';
import { libraryResult } from './libraryResult';

const ids = Object.keys(catalog).sort();
const SAMPLE_SIZE = 25;
const stride = Math.floor(ids.length / SAMPLE_SIZE);
const sample = Array.from({ length: SAMPLE_SIZE }, (_, index) => ids[index * stride]);

// Search the way a user would: by a node's own alias. Every builtin carries the
// shared 'BioNodulo builtin' tag, and the fuzzy search ignores one-character
// queries, so neither proves that this node is discoverable.
function queryFor(id: string): string {
  const aliases = catalog[id].search_aliases ?? [];
  return aliases.find(alias => alias !== 'BioNodulo builtin' && alias.length >= 2) ?? catalog[id].display_name;
}

const openLibrary = (page: Page) => page.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ }).click();

test.beforeEach(async ({ editorHost }) => {
  await editorHost.open();
});

test('lists the whole catalogue and adds a sample of it found by alias', async ({ page }) => {
  test.setTimeout(120_000);
  await openLibrary(page);
  await expect(page.locator('.node-library-footer')).toContainText(`${ids.length} nodes available`);
  const search = page.getByRole('combobox', { name: 'Search nodes' });
  for (const [index, id] of sample.entries()) {
    await test.step(`${id} via "${queryFor(id)}"`, async () => {
      await search.fill(queryFor(id));
      const result = await libraryResult(page, id);
      await expect(result.locator('.node-search-result-title')).toHaveText(catalog[id].display_name);
      await result.click();
      await expect(page.locator('.bio-node')).toHaveCount(index + 1);
      // Canvas ids are `<type>_<8 hex characters>`; compare the type exactly so
      // a sampled type that is a prefix of another cannot satisfy the check.
      await expect.poll(() => page.locator('.bio-node').evaluateAll((nodes, type) => nodes
        .filter(node => node.getAttribute('data-node-id')?.replace(/_[0-9a-f]{8}$/, '') === type)
        .map(node => node.querySelector('.bio-node-title')?.textContent?.trim()), id))
        .toEqual([catalog[id].display_name]);
    });
  }
});

test('an added node is counted by category in the workflow island', async ({ page }) => {
  await openLibrary(page);
  await page.getByRole('combobox', { name: 'Search nodes' }).fill('language model');
  await (await libraryResult(page, 'llm_prompt')).click();
  // #bn-boot also carries role="status", so open the pill by class.
  await page.locator('.island-pill').click();
  await expect(page.locator('.island-full')).toContainText('1');
  await expect(page.locator('.workflow-stats-cat', { hasText: catalog.llm_prompt.category })).toBeVisible();
});

test('node info shows the citation of a builtin added from the canvas menu', async ({ page }) => {
  const pane = page.locator('.react-flow__pane');
  await expect(pane).toBeVisible();
  const box = (await pane.boundingBox())!;
  await page.mouse.click(box.x + Math.min(320, box.width / 2), box.y + Math.min(220, box.height / 2), { button: 'right' });
  await page.getByRole('menuitem', { name: 'Add node' }).click();
  // The canvas menu's Add node opens the node search at the pointer (Quick Add).
  const quickAdd = page.getByRole('dialog', { name: 'Add node' });
  await quickAdd.getByRole('combobox', { name: 'Search for a node to add' }).fill('diamond blastx');
  await quickAdd.getByRole('option').filter({ has: page.locator('.quick-add-option-title', { hasText: /^DIAMOND Align$/ }) }).click();
  await page.locator('.bio-node[data-node-id^="diamond_align_"]').click({ button: 'right' });
  // Node info opens the inspector on its Info tab.
  await page.getByRole('menuitem', { name: 'Node info', exact: true }).click();
  const info = page.locator('aside.inspector');
  const meta = catalog.diamond_align;
  const doiUrl = (meta.citation_urls as string[])[0];
  const doi = doiUrl.replace('https://doi.org/', '');
  await expect(info.getByRole('tab', { name: 'Info' })).toHaveAttribute('aria-selected', 'true');
  await expect(info.locator('.inspector-title')).toHaveText(meta.display_name);
  await expect(info.getByText('DOI').first()).toBeVisible();
  await expect(info.getByText(doi).first()).toBeVisible();
  await expect(info.getByRole('link', { name: `${doi} (opens in your browser)` })).toHaveAttribute('href', doiUrl);
  await expect(info.getByText(meta.citation_text as string)).toBeVisible();
});

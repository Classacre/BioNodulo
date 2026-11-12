import type { Page } from '@playwright/test';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, test } from '../fixtures';
import { VIEWPORTS } from './look';

const PKG = 'CP-13';
const OUT = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));

// The host lacks a required tool, so the missing-prerequisites banner sits
// over the top of the canvas the whole time.
const hostNotReady = {
  ready: false,
  checks: { bwrap: { available: false, path: null, required: true, auto_installable: false, description: 'Linux sandbox' } },
  missing_required: ['bwrap'],
  missing_optional: [],
  message: '',
};

// Three nodes in a row 380 px apart, the first at the flow origin: unframed,
// the first one sits under the Nodes panel and all three under the banner.
const imported = {
  version: '2.0', app: 'bionodulo', name: 'Framed import', description: '',
  nodes: [
    { id: 'a', type: 'string_primitive', position: [0, 0], params: { value: 'x' } },
    { id: 'b', type: 'debug', position: [380, 0], params: {} },
    { id: 'c', type: 'debug', position: [760, 0], params: {} },
  ],
  edges: [{ id: 'ab', from: { node: 'a', output: 'value' }, to: { node: 'b', input: 'value' } }],
  groups: [], outputs: {}, parameters: [],
};

interface Box { x: number; y: number; width: number; height: number }
const box = async (page: Page, selector: string): Promise<Box> => {
  const found = await page.locator(selector).first().boundingBox();
  expect(found, `${selector} has no box`).not.toBeNull();
  return found as Box;
};

for (const size of VIEWPORTS) {
  test(`a workflow imported into a new tab opens framed beside the Nodes panel, below the banner, at ${size.width}x${size.height}`, async ({ page, editorHost }) => {
    await page.setViewportSize(size);
    editorHost.api({ '/host_status': hostNotReady });
    await editorHost.open();
    await expect(page.locator('.banner-stack .dep-banner')).toHaveCount(1, { timeout: 15_000 });

    // The open tab has a node, so the import opens a tab of its own.
    await page.keyboard.press('Control+2');
    const search = page.getByRole('combobox', { name: 'Search nodes' });
    await expect(search).toBeFocused();
    await search.fill('sleep');
    await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
    await search.press('Enter');
    await expect(page.locator('.bio-node[data-node-id^="sleep_"]')).toHaveCount(1);

    await search.blur();
    await page.keyboard.press('Control+i');
    const dialog = page.getByRole('dialog', { name: 'Import workflow' });
    await dialog.getByRole('textbox', { name: 'Workflow source' }).fill(JSON.stringify(imported));
    await dialog.getByRole('button', { name: 'Import', exact: true }).click();
    await expect(dialog).not.toBeVisible();
    await expect(page.locator('.wf-tab.active')).toContainText('Framed import');
    for (const id of ['a', 'b', 'c']) await expect(page.locator(`.react-flow__node[data-id="${id}"]`)).toBeVisible();

    const canvas = await box(page, '.workflow-canvas-host');
    const panel = await box(page, '.rail-panel-wrap');
    const banner = await box(page, '.banner-stack');
    await expect.poll(async () => {
      const nodes = await Promise.all(['a', 'b', 'c'].map(id => box(page, `.react-flow__node[data-id="${id}"]`)));
      return nodes.every(node => (
        node.x >= panel.x + panel.width
        && node.y >= banner.y + banner.height
        && node.x + node.width <= canvas.x + canvas.width
        && node.y + node.height <= canvas.y + canvas.height
      ));
    }, { message: 'every imported node inside the visible canvas, clear of the panel and the banner' }).toBe(true);

    mkdirSync(OUT, { recursive: true });
    await page.screenshot({ path: `${OUT}import-new-tab-${size.width}x${size.height}.png` });

    // A new empty tab opens at 100 % and its first node does not move the camera.
    await page.getByRole('button', { name: /new workflow tab/i }).first().click();
    await expect(page.locator('.react-flow__node')).toHaveCount(0);
    const transform = () => page.locator('.react-flow__viewport').evaluate(element => (element as HTMLElement).style.transform);
    const before = await transform();
    await search.click();
    await search.fill('debug');
    await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
    await search.press('Enter');
    await expect(page.locator('.bio-node[data-node-id^="debug_"]')).toHaveCount(1);
    expect(await transform()).toBe(before);
  });
}

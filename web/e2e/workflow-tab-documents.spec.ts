import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';

// Every open tab keeps its own unsaved mark, undo steps and close prompt.

const nodes = (page: Page) => page.locator('.react-flow__node');
const dots = (page: Page) => page.locator('.workflow-tabs .wf-tab .wf-tab-dirty');
const tab = (page: Page, index: number) => page.locator('.workflow-tabs .wf-tab:not(.wf-tab-scroll)').nth(index);
const newTab = (page: Page) => page.getByRole('button', { name: 'New workflow tab' });
const closePrompt = (page: Page) => page.locator('[aria-modal="true"]').filter({ hasText: 'Close tab with unsaved changes?' });

async function addNode(page: Page, query: string) {
  const search = page.locator('input[placeholder="Search nodes..."]');
  if (!(await search.isVisible())) await page.keyboard.press('Control+2');
  await search.fill(query);
  await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
  await search.press('Enter');
}

test.beforeEach(async ({ editorHost }) => {
  await editorHost.open();
});

test('the unsaved mark belongs to the edited tab, and undo works after switching away and back', async ({ page }) => {
  await addNode(page, 'string');
  await expect(nodes(page)).toHaveCount(1);
  await expect(tab(page, 0).locator('.wf-tab-dirty')).toHaveCount(1);
  await expect(page).toHaveTitle(/^• /);

  await newTab(page).click();
  await expect(nodes(page)).toHaveCount(0);
  await expect(tab(page, 1)).toHaveClass(/active/);
  await expect(tab(page, 1).locator('.wf-tab-dirty')).toHaveCount(0);
  await expect(tab(page, 0).locator('.wf-tab-dirty')).toHaveCount(1);
  await expect(page).not.toHaveTitle(/^• /);

  await tab(page, 0).click();
  await expect(nodes(page)).toHaveCount(1);
  // Focus leaves the tab strip for the canvas, right of the open node library.
  const pane = (await page.locator('.react-flow__pane').boundingBox())!;
  await page.mouse.click(pane.x + pane.width - 60, pane.y + 60);
  await page.keyboard.press('Control+z');
  await expect(nodes(page)).toHaveCount(0);
  // Back in the state it was loaded in: nothing is unsaved.
  await expect(dots(page)).toHaveCount(0);
  await page.keyboard.press('Control+Shift+z');
  await expect(nodes(page)).toHaveCount(1);
  await expect(tab(page, 0).locator('.wf-tab-dirty')).toHaveCount(1);
});

test('closing a clean tab never asks, closing an edited tab always does', async ({ page }) => {
  await addNode(page, 'string');
  await expect(nodes(page)).toHaveCount(1);
  await newTab(page).click();
  await newTab(page).click();
  await expect(page.locator('.workflow-tabs .wf-tab-close')).toHaveCount(3);

  // The clean tab on screen goes without a question.
  await tab(page, 2).locator('.wf-tab-close').click();
  await expect(page.locator('.workflow-tabs .wf-tab-close')).toHaveCount(2);
  await expect(closePrompt(page)).toHaveCount(0);

  // The edited tab asks, also while another tab is on screen.
  await expect(tab(page, 1)).toHaveClass(/active/);
  await tab(page, 0).locator('.wf-tab-close').click();
  await expect(closePrompt(page)).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(tab(page, 0).locator('.wf-tab-dirty')).toHaveCount(1);
  await tab(page, 0).locator('.wf-tab-close').click();
  await closePrompt(page).getByRole('button', { name: 'Close', exact: true }).click();
  await expect(page.locator('.workflow-tabs .wf-tab-close')).toHaveCount(0);
  await expect(dots(page)).toHaveCount(0);
});

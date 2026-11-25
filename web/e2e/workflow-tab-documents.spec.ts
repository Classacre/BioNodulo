import type { Page, Request } from '@playwright/test';
import { expect, test } from './fixtures';

// Every open tab keeps its own undo steps and its own saved state: a local
// tab is stored as it is edited, so it carries no unsaved mark and closes
// without a question; a cloud tab that someone else overtook says so.

const nodes = (page: Page) => page.locator('.react-flow__node');
const dots = (page: Page) => page.locator('.workflow-tabs .wf-tab .wf-tab-dirty');
const tab = (page: Page, index: number) => page.locator('.workflow-tabs .wf-tab:not(.wf-tab-scroll)').nth(index);
const newTab = (page: Page) => page.getByRole('button', { name: 'New workflow tab' });

async function addNode(page: Page, query: string) {
  const search = page.locator('input[placeholder="Search nodes..."]');
  if (!(await search.isVisible())) await page.keyboard.press('Control+2');
  await search.fill(query);
  await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
  await search.press('Enter');
}

/** The node count of each tab as this browser stored it. */
function storedNodeCounts(page: Page): Promise<number[]> {
  return page.evaluate(() => {
    const record = JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as { workflows?: Array<{ nodes: unknown[] }> };
    return (record.workflows ?? []).map(wf => wf.nodes.length);
  });
}

test.beforeEach(async ({ editorHost }) => {
  await editorHost.open();
});

test('an edit is stored as it is made and leaves no mark, and undo works after switching away and back', async ({ page }) => {
  await addNode(page, 'string');
  await expect(nodes(page)).toHaveCount(1);
  await expect.poll(() => storedNodeCounts(page)).toEqual([1]);
  await expect(dots(page)).toHaveCount(0);
  await expect(page).not.toHaveTitle(/^• /);

  await newTab(page).click();
  await expect(nodes(page)).toHaveCount(0);
  await expect(tab(page, 1)).toHaveClass(/active/);

  await tab(page, 0).click();
  await expect(nodes(page)).toHaveCount(1);
  // Focus leaves the tab strip for the canvas, right of the open node library.
  const pane = (await page.locator('.react-flow__pane').boundingBox())!;
  await page.mouse.click(pane.x + pane.width - 60, pane.y + 60);
  await page.keyboard.press('Control+z');
  await expect(nodes(page)).toHaveCount(0);
  await expect.poll(() => storedNodeCounts(page)).toEqual([0, 0]);
  await page.keyboard.press('Control+Shift+z');
  await expect(nodes(page)).toHaveCount(1);
  await expect.poll(() => storedNodeCounts(page)).toEqual([1, 0]);
  await expect(dots(page)).toHaveCount(0);
});

test('closing a tab whose edits are stored never asks', async ({ page }) => {
  await addNode(page, 'string');
  await expect(nodes(page)).toHaveCount(1);
  await newTab(page).click();
  await newTab(page).click();
  await expect(page.locator('.workflow-tabs .wf-tab-close')).toHaveCount(3);

  await tab(page, 2).locator('.wf-tab-close').click();
  await expect(page.locator('.workflow-tabs .wf-tab-close')).toHaveCount(2);
  // The edited tab, also while another tab is on screen.
  await expect(tab(page, 1)).toHaveClass(/active/);
  await tab(page, 0).locator('.wf-tab-close').click();
  await expect(page.locator('[aria-modal="true"]')).toHaveCount(0);
  await expect(page.locator('.workflow-tabs .wf-tab-close')).toHaveCount(0);
  await expect(dots(page)).toHaveCount(0);
});

test('a cloud workflow that was changed elsewhere can be saved as a copy, and nothing is lost', async ({ editorHost, page }) => {
  const account = {
    editorMode: true, cloudMode: false,
    user: { id: 'u-docs', name: 'Docs', email: 'docs@example.test' },
    team: { id: 'team-docs', name: 'Docs team' },
    accountUrl: null, clerkPublishableKey: null,
  };
  const stored = {
    id: 'wf-shared', name: 'Shared workflow', description: null, updatedAt: '2026-11-20T10:00:00.000Z',
    definition: { version: '2.0', app: 'bionodulo', nodes: [] as unknown[], edges: [], groups: [], outputs: {}, parameters: [] },
  };
  const copies: Array<{ id: string; name: string; definition: { nodes: unknown[] } }> = [];
  const refused: string[] = [];
  editorHost.api({
    '/config': account,
    '/me': { success: true, data: { ...account.user, team: account.team } },
    '/workflows': (request: Request) => {
      if (request.method() !== 'POST') return { success: true, data: [stored] };
      const body = request.postDataJSON() as { name: string; definition: { nodes: unknown[] } };
      copies.push({ id: 'wf-copy', name: body.name, definition: body.definition });
      return { success: true, data: { ...copies[0], description: null, updatedAt: '2026-11-20T10:10:00.000Z' } };
    },
  });
  // The row answers a save that names an older revision the way the website does.
  editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/workflows/wf-shared', async route => {
    const request = route.request();
    const stale = request.method() === 'PUT'
      && (request.postDataJSON() as { expectedUpdatedAt?: string }).expectedUpdatedAt !== stored.updatedAt;
    if (stale) refused.push(request.method());
    await route.fulfill({
      status: stale ? 409 : 200, contentType: 'application/json',
      body: JSON.stringify(stale ? { success: false, error: 'Workflow changed since it was opened.' } : { success: true, data: stored }),
    });
  }));
  // Loaded again as the signed-in cloud editor, with the workflow open.
  await editorHost.open();
  await expect(tab(page, 0)).toContainText('Shared workflow');

  // A teammate saves another version, then this editor changes its own.
  Object.assign(stored, { name: 'Their version', updatedAt: '2026-11-20T10:05:00.000Z' });
  await addNode(page, 'string');
  await expect(nodes(page)).toHaveCount(1);
  const saveCopy = page.getByRole('button', { name: 'Save mine as a copy' });
  await expect(saveCopy).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('button', { name: 'Load latest' })).toBeVisible();
  await expect(tab(page, 0).locator('.wf-tab-dirty')).toHaveCount(1);
  expect(refused).toEqual(['PUT']);

  await saveCopy.click();
  await expect(tab(page, 1)).toHaveClass(/active/);
  await expect(tab(page, 1)).toContainText('Shared workflow (my copy)');
  await expect(nodes(page)).toHaveCount(1);
  await expect(tab(page, 0)).toContainText('Their version');
  await expect(saveCopy).toHaveCount(0);
  await expect(dots(page)).toHaveCount(0);
  expect(copies).toHaveLength(1);
  expect(copies[0].definition.nodes).toHaveLength(1);
  await tab(page, 0).click();
  await expect(nodes(page)).toHaveCount(0);
});

import type { Page } from '@playwright/test';
import { catalog, defaultApi, expect, test, type EditorHost } from '../fixtures';
import { expectInside, look } from './look';

// Workflows you cannot lose: what was closed stays in Recently closed until it
// is removed, and two windows of the local editor never write over each
// other's workflows; the older window's tab says so.

const PKG = 'CP-66';

const smallCatalog = Object.fromEntries(['string_primitive', 'debug'].map(id => [id, catalog[id]]));

function workflow(id: string, name: string) {
  return {
    id, version: '2.0', app: 'bionodulo', name, description: '', edges: [], groups: [], outputs: {}, parameters: [],
    nodes: [{ id: `${id}-text`, type: 'string_primitive', position: [0, 0], params: { value: name } }],
  };
}

/** Opens the editor with these tabs stored in this browser, seeded once per test. */
async function openWith(editorHost: EditorHost, workflows: ReturnType<typeof workflow>[]) {
  editorHost.api({ '/object_info': smallCatalog });
  editorHost.beforeLoad(page => page.addInitScript(record => {
    if (sessionStorage.getItem('cp66.seeded')) return;
    sessionStorage.setItem('cp66.seeded', '1');
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify(record));
  }, { version: 1, activeIndex: 0, workflows }));
  await editorHost.open('/');
}

const tabs = (page: Page) => page.getByRole('tablist', { name: 'Open workflows' }).getByRole('tab');
const tab = (page: Page, name: string) => page.getByRole('tab', { name, exact: true });
const tabItem = (page: Page, name: string) => page.locator('.workflow-tabs .wf-tab').filter({ has: tab(page, name) });
const peek = (page: Page) => page.locator('.island > .island-peek');

async function fileMenu(page: Page, item: string) {
  await page.getByRole('button', { name: 'Menu', exact: true }).click();
  await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'File', exact: true }).hover();
  await page.getByRole('menu', { name: 'File', exact: true }).getByRole('menuitem', { name: item }).click();
}

async function renameOpenTab(page: Page, name: string) {
  await page.locator('.workflow-tabs .wf-tab.active').dblclick();
  const input = page.locator('.workflow-tabs .wf-tab.active input');
  await input.fill(name);
  await input.press('Enter');
}

/** A second window of the same editor: same origin and storage, its own page and stubbed host. */
async function secondWindow(page: Page): Promise<Page> {
  const other = await page.context().newPage();
  await other.route(url => url.pathname.startsWith('/api/'), route => {
    const reply = { ...defaultApi, '/object_info': smallCatalog }[new URL(route.request().url()).pathname.slice('/api'.length)] ?? {};
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(reply) });
  });
  await other.routeWebSocket(url => url.pathname.startsWith('/ws'), () => {});
  await other.goto('/', { waitUntil: 'domcontentloaded' });
  await other.locator('#bn-boot').waitFor({ state: 'detached' });
  return other;
}

test.describe('Recently closed', () => {
  test('keeps what was closed with how many there are; Reopen, Remove with Undo, and Remove all after a question', async ({ editorHost, page }) => {
    await openWith(editorHost, [
      workflow('a', 'Alpha'), workflow('b', 'Beta pipeline with a long name for the list'), workflow('c', 'Gamma'), workflow('d', 'Delta'),
    ]);
    for (const name of ['Beta pipeline with a long name for the list', 'Gamma', 'Delta']) {
      await page.getByRole('button', { name: `Close ${name}` }).click();
    }
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(tabs(page)).toHaveText(['Alpha']);

    await fileMenu(page, 'Recently closed…');
    const dialog = page.getByRole('dialog', { name: 'Recently closed' });
    await expect(dialog).toContainText('3 closed workflows. Each stays here until you remove it.');
    await expect(dialog.getByRole('listitem')).toHaveCount(3);
    await expectInside(dialog.getByRole('button', { name: 'Remove Beta pipeline with a long name for the list' }), dialog);
    await look(page, PKG, '1-recently-closed');

    await dialog.getByRole('button', { name: 'Remove Gamma' }).click();
    await expect(dialog).toContainText('2 closed workflows.');
    const removed = dialog.getByRole('status');
    await expect(removed).toHaveText(/Removed “Gamma” from Recently closed/);
    await look(page, PKG, '2-removed-with-undo');
    await removed.getByRole('button', { name: 'Undo' }).click();
    await expect(dialog).toContainText('3 closed workflows.');

    await dialog.getByRole('button', { name: 'Reopen Delta' }).click();
    await expect(dialog).toHaveCount(0);
    await expect(tabs(page)).toHaveText(['Alpha', 'Delta']);
    await expect(tab(page, 'Delta')).toHaveAttribute('aria-selected', 'true');

    await fileMenu(page, 'Recently closed…');
    await page.getByRole('dialog', { name: 'Recently closed' }).getByRole('button', { name: 'Remove all' }).click();
    const question = page.getByRole('dialog', { name: 'Remove all 2 closed workflows?' });
    await expect(question).toContainText('They can no longer be reopened afterwards.');
    // Shot once the question has finished coming in.
    await question.evaluate(element => Promise.all(element.getAnimations().map(animation => animation.finished)));
    await look(page, PKG, '3-remove-all-question');
    await question.getByRole('button', { name: 'Remove all' }).click();
    await expect(page.getByRole('dialog', { name: 'Recently closed' })).toContainText('No closed workflows.');
    // Nothing is left to reopen, after a reload too.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#bn-boot').waitFor({ state: 'detached' });
    await page.getByRole('button', { name: 'Menu', exact: true }).click();
    await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'File', exact: true }).hover();
    await expect(page.getByRole('menu', { name: 'File', exact: true }).getByRole('menuitem', { name: 'Recently closed…' })).toBeDisabled();
  });

  test('a closed workflow is still there after a reload, at its place when reopened', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'Alpha'), workflow('b', 'Beta'), workflow('c', 'Gamma')]);
    await page.getByRole('button', { name: 'Close Beta' }).click();
    await expect(tabs(page)).toHaveText(['Alpha', 'Gamma']);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#bn-boot').waitFor({ state: 'detached' });
    await fileMenu(page, 'Recently closed…');
    await page.getByRole('dialog', { name: 'Recently closed' }).getByRole('button', { name: 'Reopen Beta' }).click();
    await expect(tabs(page)).toHaveText(['Alpha', 'Beta', 'Gamma']);
    await expect(page.locator('.react-flow__node').getByText('Beta').first()).toBeVisible();
  });
});

test.describe('two windows of the editor', () => {
  test('the older window says so on its tab, keeps nothing it did not change, and loads the newer version on request', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('w', 'Shared'), workflow('x', 'Other')]);
    const other = await secondWindow(page);
    await expect(tabs(other)).toHaveText(['Shared', 'Other']);
    await renameOpenTab(other, 'Shared, edited in the second window');
    await expect.poll(() => other.evaluate(() => (JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as {
      workflows?: Array<{ name: string }>;
    }).workflows?.map(wf => wf.name))).toEqual(['Shared, edited in the second window', 'Other']);

    await page.bringToFront();
    await expect(tabItem(page, 'Shared').locator('.wf-tab-dirty')).toHaveCount(1);
    await expect(tabItem(page, 'Shared')).toHaveAttribute('title', /^Shared\nAnother window of the editor saved a newer version/);
    // It says so in words too, and its mark is a ring: nothing of this window's is lost.
    await expect(peek(page).locator('.island-peek-title')).toContainText('“Shared” shows an older version');
    await expect(peek(page).getByRole('button', { name: 'Load the other window’s version' })).toBeVisible();
    await expect(tabItem(page, 'Shared').locator('.wf-tab-dirty')).toHaveClass(/\bis-behind\b/);
    await look(page, PKG, '4-two-windows-older-tab');

    // An edit in the other workflow is stored, and the newer version of Shared stays.
    await tab(page, 'Other').click();
    await renameOpenTab(page, 'Other, edited in the first window');
    await expect.poll(() => page.evaluate(() => (JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as {
      workflows?: Array<{ name: string }>;
    }).workflows?.map(wf => wf.name))).toEqual(['Shared, edited in the second window', 'Other, edited in the first window']);

    await tab(page, 'Shared').click({ button: 'right' });
    const menu = page.getByRole('menu', { name: 'Actions for Shared' });
    await expect(menu.getByRole('menuitem', { name: 'Keep mine as a copy' })).toBeVisible();
    await look(page, PKG, '5-two-windows-tab-menu');
    await menu.getByRole('menuitem', { name: 'Load the other window’s version' }).click();
    await expect(tabs(page)).toHaveText(['Shared, edited in the second window', 'Other, edited in the first window']);
    await expect(tabItem(page, 'Shared, edited in the second window').locator('.wf-tab-dirty')).toHaveCount(0);
    await other.close();
  });

  test('a change made in the older window is not stored, and says so with both ways out', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('w', 'Shared'), workflow('x', 'Other')]);
    const other = await secondWindow(page);
    await expect(tabs(other)).toHaveText(['Shared', 'Other']);
    await renameOpenTab(other, 'Shared, edited in the second window');
    await expect.poll(() => other.evaluate(() => (JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as {
      workflows?: Array<{ name: string }>;
    }).workflows?.map(wf => wf.name))).toEqual(['Shared, edited in the second window', 'Other']);

    await page.bringToFront();
    await renameOpenTab(page, 'Shared, edited in the first window');
    const title = '“Shared, edited in the first window” is no longer being saved';
    await expect(peek(page).locator('.island-peek-title')).toContainText(title);
    await expect(peek(page).getByRole('button', { name: 'Load the other window’s version' })).toBeVisible();
    await expect(peek(page).getByRole('button', { name: 'Keep mine as a copy' })).toBeVisible();
    const mark = tabItem(page, 'Shared, edited in the first window').locator('.wf-tab-dirty');
    await expect(mark).toHaveCount(1);
    await expect(mark).not.toHaveClass(/\bis-behind\b/);
    await look(page, PKG, '6-two-windows-not-stored');

    await peek(page).getByRole('button', { name: 'Keep mine as a copy' }).click();
    await expect(tabs(page)).toHaveText([
      'Shared, edited in the second window', 'Other', 'Shared, edited in the first window (my copy)',
    ]);
    await expect(page.getByText(title)).toHaveCount(0);
    await other.close();
  });
});

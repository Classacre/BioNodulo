import { readFileSync } from 'node:fs';
import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectInside, expectNoOverlap, look, settled } from './look';

// Workflows you cannot lose: what a tab says about its work, closing and
// reopening tabs, Ctrl+S, the camera kept per tab and the export dialog.

const PKG = 'UX-12';

const smallCatalog = Object.fromEntries(['string_primitive', 'debug'].map(id => [id, catalog[id]]));

interface StoredWorkflow {
  id: string; version: string; app: string; name: string; description: string;
  nodes: Array<{ id: string; type: string; position: [number, number]; params: Record<string, unknown> }>;
  edges: never[]; groups: never[]; outputs: Record<string, never>; parameters: never[];
}

function workflow(id: string, name: string, x = 0): StoredWorkflow {
  return {
    id, version: '2.0', app: 'bionodulo', name, description: '', edges: [], groups: [], outputs: {}, parameters: [],
    nodes: [{ id: `${id}-text`, type: 'string_primitive', position: [x, 0], params: { value: name } }],
  };
}

/**
 * Opens the editor with these tabs stored in this browser. They are seeded
 * once per test, not on every load, so a reload shows what the editor stored.
 */
async function openWith(editorHost: EditorHost, workflows: StoredWorkflow[], activeIndex = 0) {
  editorHost.api({ '/object_info': smallCatalog });
  editorHost.beforeLoad(page => page.addInitScript(record => {
    if (sessionStorage.getItem('ux12.seeded')) return;
    sessionStorage.setItem('ux12.seeded', '1');
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify(record));
  }, { version: 1, activeIndex, workflows }));
  await editorHost.open('/');
}

const tabs = (page: Page) => page.getByRole('tablist', { name: 'Open workflows' }).getByRole('tab');
const tab = (page: Page, name: string) => page.getByRole('tab', { name, exact: true });
const tabItem = (page: Page, name: string) => page.locator('.workflow-tabs .wf-tab').filter({ has: tab(page, name) });
const orangeDot = (page: Page, name: string) => tabItem(page, name).locator('.wf-tab-dirty');
const nodes = (page: Page) => page.locator('.react-flow__node');

async function reload(page: Page) {
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
}

/** Whether leaving the page would ask first. */
function leavingAsks(page: Page): Promise<boolean> {
  return page.evaluate(() => {
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  });
}

async function storedNames(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const record = JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as { workflows?: Array<{ name: string }> };
    return (record.workflows ?? []).map(wf => wf.name);
  });
}

async function renameOpenTab(page: Page, name: string) {
  await page.locator('.workflow-tabs .wf-tab.active').dblclick();
  const input = page.locator('.workflow-tabs .wf-tab.active input');
  await input.fill(name);
  await input.press('Enter');
}

/** The storage of this page refuses every write from now on, as a full one does. */
async function fillStorage(page: Page) {
  await page.evaluate(() => {
    Storage.prototype.setItem = () => { throw new DOMException('The quota has been exceeded.', 'QuotaExceededError'); };
  });
}

test.describe('the saved state', () => {
  test('a stored edit leaves no mark, closes without a question and leaves the page without one', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'Alpha'), workflow('b', 'Beta')]);
    await renameOpenTab(page, 'Alpha edited');
    await expect.poll(() => storedNames(page)).toEqual(['Alpha edited', 'Beta']);
    await expect(orangeDot(page, 'Alpha edited')).toHaveCount(0);
    await expect(tabItem(page, 'Alpha edited')).toHaveAttribute('title', /^Alpha edited\nSaved on this computer · /);
    await expect(page).not.toHaveTitle(/^• /);
    expect(await leavingAsks(page)).toBe(false);

    await page.getByRole('button', { name: 'Close Alpha edited' }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(tabs(page)).toHaveCount(1);
  });

  test('a write the browser refuses shows the orange mark with its reason, and closing offers three answers', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'Stored'), workflow('b', 'Refused')], 1);
    await expect(nodes(page)).toHaveCount(1);
    await fillStorage(page);
    await renameOpenTab(page, 'Refused edit');
    await expect(orangeDot(page, 'Refused edit')).toHaveCount(1);
    await expect(orangeDot(page, 'Stored')).toHaveCount(0);
    await expect(tabItem(page, 'Refused edit')).toHaveAttribute('title', /this computer refused to store it/);
    await expect(page).toHaveTitle(/^• Refused edit/);
    expect(await leavingAsks(page)).toBe(true);
    await look(page, PKG, '1-saved-and-refused-tabs');

    await page.getByRole('button', { name: 'Close Refused edit' }).click();
    const question = page.getByRole('dialog', { name: 'Close “Refused edit”?' });
    await expect(question).toContainText('This workflow could not be saved on this computer.');
    const answers = question.getByRole('button');
    await expect(answers).toHaveText(['Close anyway', 'Cancel', 'Save a copy']);
    await expect(question.getByRole('button', { name: 'Save a copy' })).toBeFocused();
    // The three answers sit on one row.
    const tops = await answers.evaluateAll(buttons => buttons.map(button => Math.round(button.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
    await look(page, PKG, '4-close-question');

    const download = page.waitForEvent('download');
    await question.getByRole('button', { name: 'Save a copy' }).click();
    expect((await download).suggestedFilename()).toBe('Refused edit.json');
    await expect(tabs(page)).toHaveText(['Stored']);
  });
});

test.describe('closing and reopening tabs', () => {
  test('"Close other tabs" on fourteen tabs offers Undo, which brings all thirteen back at their places', async ({ editorHost, page }) => {
    const fourteen = Array.from({ length: 14 }, (_, index) => workflow(`w${index}`, `Workflow ${index + 1}`));
    await openWith(editorHost, fourteen, 13);
    await expect(tabs(page)).toHaveCount(14);
    // The open tab is scrolled into view (smoothly), "+" stays on screen beside the strip.
    await expect.poll(async () => {
      const [item, strip] = [await tabItem(page, 'Workflow 14').boundingBox(), await page.locator('.workflow-tabs-strip').boundingBox()];
      return item!.x >= strip!.x - 0.5 && item!.x + item!.width <= strip!.x + strip!.width + 0.5;
    }).toBe(true);
    await expect(page.getByRole('button', { name: 'Scroll tabs left' })).toBeVisible();
    await expectInside(page.getByRole('button', { name: 'New workflow tab' }), page.locator('.workflow-tabs'));
    await look(page, PKG, '2-fifteen-tabs');

    await tab(page, 'Workflow 14').click({ button: 'right' });
    const menu = page.getByRole('menu', { name: 'Actions for Workflow 14' });
    // The menu opens below its tab, not over it.
    const [tabBox, menuBox] = [await tab(page, 'Workflow 14').boundingBox(), await menu.boundingBox()];
    expect(menuBox!.y).toBeGreaterThanOrEqual(tabBox!.y + tabBox!.height);
    await menu.getByRole('menuitem', { name: 'Close other tabs' }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(tabs(page)).toHaveText(['Workflow 14']);
    const undo = page.getByRole('button', { name: 'Undo' });
    await expect(page.getByText('Closed 13 tabs')).toBeVisible();
    await expectNoOverlap(page.getByText('Closed 13 tabs'), page.locator('.workflow-tabs'));
    await look(page, PKG, '3-closed-tabs-toast');

    await undo.click();
    await expect(tabs(page)).toHaveText(fourteen.map(wf => wf.name));
    await expect(tab(page, 'Workflow 14')).toHaveAttribute('aria-selected', 'true');
  });

  test('File > Reopen closed tab brings back the last closed workflow at its place, also after a reload', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'Alpha'), workflow('b', 'Beta'), workflow('c', 'Gamma')]);
    await page.getByRole('button', { name: 'Close Beta' }).click();
    await expect(tabs(page)).toHaveText(['Alpha', 'Gamma']);
    await expect.poll(() => storedNames(page)).toEqual(['Alpha', 'Gamma']);
    await reload(page);

    await page.getByRole('button', { name: 'Menu', exact: true }).click();
    await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'File', exact: true }).hover();
    await page.getByRole('menu', { name: 'File', exact: true }).getByRole('menuitem', { name: 'Reopen closed tab' }).click();
    await expect(tabs(page)).toHaveText(['Alpha', 'Beta', 'Gamma']);
    await expect(tab(page, 'Beta')).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('.react-flow__node').getByText('Beta').first()).toBeVisible();
  });

  test('tabs are reached and used with the keyboard; the tab menu closes with Escape', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'Alpha'), workflow('b', 'Beta'), workflow('c', 'Gamma')]);
    await tab(page, 'Alpha').focus();
    await page.keyboard.press('ArrowRight');
    await expect(tab(page, 'Beta')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(tab(page, 'Beta')).toHaveAttribute('aria-selected', 'true');
    await page.keyboard.press('Shift+F10');
    const menu = page.getByRole('menu', { name: 'Actions for Beta' });
    await expect(menu).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(menu).toHaveCount(0);
    await tab(page, 'Beta').focus();
    await page.keyboard.press('F2');
    await page.keyboard.press('Control+A');
    await page.keyboard.type('Beta renamed');
    await page.keyboard.press('Enter');
    await expect(tab(page, 'Beta renamed')).toBeVisible();
    await tab(page, 'Beta renamed').focus();
    await page.keyboard.press('Delete');
    await expect(tabs(page)).toHaveText(['Alpha', 'Gamma']);
  });
});

test.describe('Ctrl+S and names', () => {
  test('Ctrl+S downloads the open workflow as JSON and says so', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'My QC flow')]);
    await page.locator('.react-flow__pane').click({ position: { x: 600, y: 400 } });
    const download = page.waitForEvent('download');
    await page.keyboard.press('Control+S');
    const file = await download;
    expect(file.suggestedFilename()).toBe('My QC flow.json');
    const saved = JSON.parse(readFileSync((await file.path())!, 'utf8')) as StoredWorkflow;
    expect(saved.name).toBe('My QC flow');
    expect(saved.nodes.map(node => node.id)).toEqual(['a-text']);
    await expect(page.getByText('Saved a copy: My QC flow.json')).toBeVisible();
  });

  test('importing a second file of the same name opens "<name> (2)"', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'My QC flow')]);
    await page.keyboard.press('Control+I');
    const dialog = page.getByRole('dialog', { name: 'Import workflow' });
    await dialog.locator('input[type=file]').setInputFiles({
      name: 'qc.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(workflow('a', 'My QC flow'))),
    });
    await dialog.getByRole('button', { name: 'Import', exact: true }).click();
    await expect(tabs(page)).toHaveText(['My QC flow', 'My QC flow (2)']);
  });
});

test.describe('a template link', () => {
  const template = { id: 'linked', name: 'Linked template', filename: 'linked.json', description: '', category: 'Demo', tags: [], tools: [], node_count: 1 };

  /** The template answers only once `release` is called; `requested` resolves when it is asked for. */
  function slowTemplate(editorHost: EditorHost) {
    let release!: () => void;
    let markRequested!: () => void;
    const released = new Promise<void>(resolve => { release = resolve; });
    const requested = new Promise<void>(resolve => { markRequested = resolve; });
    editorHost.api({ '/workflow_templates': { templates: [template] } });
    editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/workflow_templates/linked.json', async route => {
      markRequested();
      await released;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(workflow('template', 'Linked template', 200)) });
    }));
    return { release, requested };
  }

  test('fills the untouched blank tab as one undo step', async ({ editorHost, page }) => {
    const link = slowTemplate(editorHost);
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open('/?template=linked');
    await link.requested;
    link.release();
    await expect(tabs(page)).toHaveText(['Linked template']);
    await expect(nodes(page)).toHaveCount(1);
    await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
    await page.keyboard.press('Control+Z');
    await expect(nodes(page)).toHaveCount(0);
  });

  test('never replaces what was typed into the blank tab while the template loaded', async ({ editorHost, page }) => {
    const link = slowTemplate(editorHost);
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open('/?template=linked');
    await link.requested;
    await renameOpenTab(page, 'Typed meanwhile');
    link.release();
    await expect(tabs(page)).toHaveText(['Typed meanwhile', 'Linked template']);
    await expect(tab(page, 'Linked template')).toHaveAttribute('aria-selected', 'true');
  });
});

test.describe('the camera kept per tab', () => {
  const transform = (page: Page) => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);

  async function panAndZoom(page: Page, pane: Locator, dx: number) {
    const box = (await pane.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, -240);
    await page.mouse.down({ button: 'middle' });
    await page.mouse.move(box.x + box.width / 2 + dx, box.y + box.height / 2 + 40, { steps: 6 });
    await page.mouse.up({ button: 'middle' });
    await settled(page, { quietFrames: 3 });
  }

  test('comes back exactly after a reload, and each tab keeps its own', async ({ editorHost, page }) => {
    await openWith(editorHost, [workflow('a', 'Alpha'), workflow('b', 'Beta', 400)]);
    const pane = page.locator('.react-flow__pane');
    await settled(page, { quietFrames: 3 });
    await panAndZoom(page, pane, 120);
    const alpha = await transform(page);

    await tab(page, 'Beta').click();
    await settled(page, { quietFrames: 3 });
    await panAndZoom(page, pane, -90);
    const beta = await transform(page);
    expect(beta).not.toBe(alpha);

    await tab(page, 'Alpha').click();
    await settled(page, { quietFrames: 3 });
    expect(await transform(page)).toBe(alpha);
    await tab(page, 'Beta').click();
    await settled(page, { quietFrames: 3 });
    expect(await transform(page)).toBe(beta);

    await reload(page);
    await settled(page, { quietFrames: 3 });
    expect(await transform(page)).toBe(beta);
    await tab(page, 'Alpha').click();
    await settled(page, { quietFrames: 3 });
    expect(await transform(page)).toBe(alpha);
  });
});

test.describe('the export dialog', () => {
  test('has a tab per format with one download named after its file; the image tab downloads a real PNG', async ({ editorHost, page }) => {
    editorHost.api({ '/workflow/export': (request: { postDataJSON(): { format: string } }) => ({ content: `# ${request.postDataJSON().format}` }) });
    await openWith(editorHost, [workflow('a', 'My QC flow')]);
    await page.keyboard.press('Control+E');
    const dialog = page.getByRole('dialog', { name: 'Export workflow' });
    await expect(dialog.getByRole('checkbox', { name: /JSON only/ })).toHaveCount(0);
    const formats = dialog.getByRole('tablist', { name: 'File format' });
    await expect(formats.getByRole('tab')).toHaveText(['Image', 'JSON', 'Snakemake', 'Nextflow', 'CWL', 'Galaxy', 'References']);
    await expect(dialog.getByRole('img', { name: 'Workflow thumbnail preview' })).toBeVisible();
    await expectInside(dialog.getByRole('img', { name: 'Workflow thumbnail preview' }), dialog);
    await expect(dialog.locator('.modal-footer .btn-primary')).toHaveText('Download .png');
    await look(page, PKG, '5-export-image');
    // The format tabs stay on one line in a narrow window.
    await page.setViewportSize({ width: 1024, height: 700 });
    const tops = await formats.getByRole('tab').evaluateAll(list => list.map(item => Math.round(item.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
    await page.setViewportSize({ width: 1280, height: 800 });

    const download = page.waitForEvent('download');
    await dialog.getByRole('button', { name: 'Download .png' }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe('My QC flow.png');
    expect(Array.from(readFileSync((await file.path())!).subarray(0, 4))).toEqual([0x89, 0x50, 0x4e, 0x47]);

    await formats.getByRole('tab', { name: 'JSON' }).click();
    await expect(dialog.getByRole('textbox')).toHaveValue(/"name": "My QC flow"/);
    await expect(dialog.locator('.modal-footer .btn-primary')).toHaveText('Download .json');
    await look(page, PKG, '5-export-json');

    for (const [name, extension] of [['Snakemake', '.smk'], ['Nextflow', '.nf'], ['CWL', '.cwl-bundle.json'], ['Galaxy', '.ga']]) {
      await formats.getByRole('tab', { name }).click();
      await expect(dialog.locator('.modal-footer .btn-primary')).toHaveText(`Download ${extension}`);
      await expect(dialog.locator('.modal-footer .btn-primary')).toBeEnabled();
    }
  });
});

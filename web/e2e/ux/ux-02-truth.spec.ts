import { readFileSync } from 'node:fs';
import type { Page } from '@playwright/test';
import * as decoding from 'lib0/decoding';
import * as encoding from 'lib0/encoding';
import * as syncProtocol from 'y-protocols/sync';
import * as Y from 'yjs';
import { catalog, expect, test } from '../fixtures';
import { expectInside, expectNoOverlap, expectTextNotClipped, look } from './look';

const PKG = 'UX-02';
// Later fixes to the same behaviour, shot into their own folder.
const FOLLOW_UP = 'CP-06';

// A few real node types, so a search for "string" or "sleep" has one obvious
// top hit whatever the ranking of the full catalogue does.
const smallCatalog = Object.fromEntries(
  ['string_primitive', 'string_operations', 'sleep'].map(id => [id, catalog[id]]),
);

const fastqTemplate = JSON.parse(
  readFileSync(new URL('../../../templates/fastq_qc_pipeline.json', import.meta.url), 'utf8'),
);

const templateList = {
  templates: [
    {
      id: 'fastq_qc_pipeline', name: 'FASTQ QC Pipeline', filename: 'fastq_qc_pipeline.json',
      description: 'Quality control pipeline for sequencing reads using FastQC and MultiQC',
      category: 'Quality Control', tags: ['fastq', 'qc'], tools: ['fastqc', 'multiqc'], node_count: 9,
    },
    {
      id: 'variant_calling', name: 'Variant Calling', filename: 'variant_calling.json',
      description: 'Align reads and call variants', category: 'Genomics', tags: ['vcf'], tools: ['bwa'], node_count: 6,
    },
    {
      id: 'rna_seq', name: 'RNA-seq Expression', filename: 'rna_seq.json',
      description: 'Quantify transcripts', category: 'Transcriptomics', tags: ['rna'], tools: ['salmon'], node_count: 5,
    },
  ],
};

const hostNotReady = {
  ready: false,
  checks: {
    bwrap: { available: false, path: null, required: true, auto_installable: false, description: 'Linux sandbox' },
    pixi: { available: true, path: '/usr/bin/pixi', required: true, auto_installable: true, description: 'Package manager' },
  },
  missing_required: ['bwrap'],
  missing_optional: [],
  message: '',
};

const resolveWithIssues = {
  missing_nodes: [],
  missing_executables: [{ name: 'fastqc', conda_package: 'fastqc', node_types: ['fastqc'], message: '' }],
  missing_packages: [],
  missing_r_packages: [],
  required_packages: ['fastqc'],
  env_id: 'env-qc-1',
  env_ready: false,
  installable: true,
  errors: [],
  has_issues: true,
  summary: '1 tool missing',
};

const viewportTransform = (page: Page) => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
const zoomOf = async (page: Page) => Number((await viewportTransform(page)).match(/scale\(([\d.]+)\)/)?.[1]);
const searchNodes = (page: Page) => page.locator('input[placeholder="Search nodes..."]');
// The canvas menu's Add node opens the node search at the pointer (Quick Add).
const quickAddSearch = (page: Page) => page.getByRole('combobox', { name: 'Search for a node to add' });

// Adds the top search hit from the Nodes panel and closes the panel again.
async function addFromLibrary(page: Page, query: string) {
  await page.keyboard.press('Control+2');
  await expect(searchNodes(page)).toBeFocused();
  await page.keyboard.type(query);
  await page.keyboard.press('Enter');
  await page.keyboard.press('Escape');
  await expect(searchNodes(page)).toHaveCount(0);
}

const hostedEditorConfig = {
  cloudMode: false,
  editorMode: true,
  user: { id: 'u1', name: 'Cloud User', email: 'cloud@example.com' },
  team: { id: 't1', name: 'Team' },
  plan: 'free',
  credits: { remaining: 100, total: 500 },
  accountUrl: null,
  clerkPublishableKey: null,
};

const replaceDialog = (page: Page) => page.getByRole('dialog', { name: 'Replace the open workflow?' });

/**
 * A collaboration server for one room that already holds `nodes`: it answers
 * the editor's y-websocket sync request with the whole document, the way the
 * room hands a shared workflow to a peer who joins.
 */
async function serveCollabRoom(page: Page, nodes: Array<{ id: string; type: string; position: [number, number] }>) {
  const room = new Y.Doc();
  room.getMap('meta').set('name', 'Shared QC');
  for (const node of nodes) room.getMap('nodes').set(node.id, { ...node, params: {} });
  await page.routeWebSocket(url => url.pathname.startsWith('/ws/collab'), ws => {
    ws.onMessage(message => {
      if (typeof message === 'string') return;
      const decoder = decoding.createDecoder(new Uint8Array(message));
      if (decoding.readVarUint(decoder) !== 0) return; // awareness: nobody else is here
      const reply = encoding.createEncoder();
      encoding.writeVarUint(reply, 0);
      syncProtocol.readSyncMessage(decoder, reply, room, null);
      if (encoding.length(reply) > 1) ws.send(Buffer.from(encoding.toUint8Array(reply)));
    });
  });
}

test.describe('the editor does not lie or jump', () => {
  test('adding nodes leaves the camera alone and a new tab opens at 100 %', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open();
    const nodes = page.locator('.react-flow__node');
    const start = await viewportTransform(page);
    expect(await zoomOf(page)).toBe(1);

    await addFromLibrary(page, 'string');
    await expect(nodes).toHaveCount(1);
    expect(await viewportTransform(page)).toBe(start);

    await page.keyboard.press('Control+K');
    await page.getByRole('textbox', { name: 'Search commands' }).fill('sleep');
    await page.getByRole('option', { name: /Add Sleep/ }).first().click();
    await expect(nodes).toHaveCount(2);
    expect(await viewportTransform(page)).toBe(start);

    const box = (await page.locator('.react-flow__pane').boundingBox())!;
    await page.mouse.click(box.x + 260, box.y + 160, { button: 'right' });
    await page.getByRole('menuitem', { name: 'Add node' }).click();
    await expect(quickAddSearch(page)).toBeFocused();
    await page.keyboard.type('string');
    await page.keyboard.press('Enter');
    await expect(nodes).toHaveCount(3);
    expect(await viewportTransform(page)).toBe(start);

    await page.getByRole('button', { name: 'New workflow tab' }).click();
    await expect(nodes).toHaveCount(0);
    expect(await zoomOf(page)).toBe(1);
    const newTab = await viewportTransform(page);
    await addFromLibrary(page, 'string');
    await expect(nodes).toHaveCount(1);
    await page.waitForTimeout(400);
    expect(await viewportTransform(page)).toBe(newTab);
    const width = (await nodes.first().boundingBox())!.width;
    expect(width).toBeGreaterThan(180);
    expect(width).toBeLessThan(300);
    await look(page, PKG, 'new-tab-one-node');
  });

  test('fit view never magnifies past 100 % and is ignored on an empty canvas', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open();
    await page.locator('.react-flow__controls-fitview').click();
    await addFromLibrary(page, 'string');
    await expect(page.locator('.react-flow__node')).toHaveCount(1);
    await page.waitForTimeout(400);
    expect(await zoomOf(page)).toBe(1);

    await page.locator('.react-flow__controls-zoomin').click();
    await page.locator('.react-flow__controls-zoomin').click();
    expect(await zoomOf(page)).toBeGreaterThan(1);
    await page.locator('.react-flow__controls-fitview').click();
    await page.waitForTimeout(400);
    expect(await zoomOf(page)).toBeLessThanOrEqual(1);

    await page.locator('.react-flow__controls-zoomin').click();
    const box = (await page.locator('.react-flow__pane').boundingBox())!;
    await page.mouse.click(box.x + 260, box.y + 160, { button: 'right' });
    await page.getByRole('menuitem', { name: 'Fit view' }).click();
    await page.waitForTimeout(400);
    expect(await zoomOf(page)).toBeLessThanOrEqual(1);

    await page.locator('.react-flow__controls-zoomin').click();
    await page.keyboard.press('Control+K');
    await page.getByRole('textbox', { name: 'Search commands' }).fill('Fit all nodes');
    await page.getByRole('option', { name: /Fit all nodes/ }).first().click();
    await page.waitForTimeout(400);
    expect(await zoomOf(page)).toBeLessThanOrEqual(1);
  });

  test('Space-drag pans from anywhere; a plain drag still selects; Space still types', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open();
    await addFromLibrary(page, 'string');
    const node = page.locator('.react-flow__node').first();
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    // Top left of the canvas: clear of the node (centre), the minimap and the
    // controls (bottom corners).
    const empty = { x: pane.x + 260, y: pane.y + 160 };
    await page.mouse.click(empty.x, empty.y);

    const before = await viewportTransform(page);
    await page.keyboard.down('Space');
    await page.mouse.move(empty.x, empty.y);
    await page.mouse.down();
    await page.mouse.move(empty.x + 60, empty.y + 40, { steps: 6 });
    await page.mouse.up();
    await page.keyboard.up('Space');
    expect(await viewportTransform(page)).not.toBe(before);

    const nodeBox = (await node.boundingBox())!;
    const nodePosition = await node.evaluate(el => (el as HTMLElement).style.transform);
    const beforeNodeDrag = await viewportTransform(page);
    await page.keyboard.down('Space');
    await page.mouse.move(nodeBox.x + 40, nodeBox.y + 12);
    await page.mouse.down();
    await page.mouse.move(nodeBox.x + 100, nodeBox.y + 52, { steps: 6 });
    await page.mouse.up();
    await page.keyboard.up('Space');
    expect(await viewportTransform(page)).not.toBe(beforeNodeDrag);
    expect(await node.evaluate(el => (el as HTMLElement).style.transform)).toBe(nodePosition);

    const afterPan = await viewportTransform(page);
    await page.mouse.move(empty.x, empty.y);
    await page.mouse.down();
    await page.mouse.move(empty.x - 80, empty.y - 60, { steps: 6 });
    await expect(page.locator('.react-flow__selection')).toBeVisible();
    await page.mouse.up();
    expect(await viewportTransform(page)).toBe(afterPan);

    const field = node.locator('textarea, input[type="text"]').first();
    await field.click();
    await field.press('End');
    await page.keyboard.type('a b');
    await expect(field).toHaveValue(/a b$/);
    expect(await page.evaluate(() => document.scrollingElement?.scrollTop ?? 0)).toBe(0);
  });

  test('every node-search opener takes typing straight away', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open();
    await page.keyboard.press('Control+2');
    // The panel's code loads on first open; the caret is there as soon as it shows.
    await expect(searchNodes(page)).toBeFocused();
    await page.keyboard.type('sleep');
    await expect(searchNodes(page)).toHaveValue('sleep');

    await page.locator('.react-flow__pane').click({ position: { x: 900, y: 500 } });
    await page.keyboard.press('Control+F');
    await expect(searchNodes(page)).toBeFocused();
    await page.keyboard.type('string');
    await expect(searchNodes(page)).toHaveValue('string');
    await look(page, PKG, 'nodes-after-ctrl-f');

    await page.keyboard.press('Escape');
    await expect(searchNodes(page)).toHaveCount(0);
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    await page.mouse.click(pane.x + 260, pane.y + 160, { button: 'right' });
    await page.getByRole('menuitem', { name: 'Add node' }).click();
    await expect(quickAddSearch(page)).toBeFocused();
    await page.keyboard.type('sleep');
    await expect(quickAddSearch(page)).toHaveValue('sleep');
  });

  test('the templates gallery is ready for typing and Enter loads the first card', async ({ editorHost, page }) => {
    editorHost.api({
      '/workflow_templates': templateList,
      '/workflow_templates/fastq_qc_pipeline.json': fastqTemplate,
    });
    await editorHost.open();
    await page.keyboard.press('Control+3');
    const dialog = page.getByRole('dialog', { name: 'Templates' });
    const search = dialog.getByRole('textbox', { name: 'Search templates' });
    await expect(dialog.getByText('Variant Calling')).toBeVisible();
    await expect(search).toBeFocused();
    await page.keyboard.type('fastq qc');
    await expect(search).toHaveValue('fastq qc');
    await expect(dialog.locator('.template-card').first()).toContainText('FASTQ QC Pipeline');
    await expect(dialog.locator('.template-rank-badge')).toHaveCount(0);
    await expect(dialog.locator('.template-card-meta')).not.toContainText(/#\d/);
    for (const size of [{ width: 1440, height: 900 }, { width: 1024, height: 700 }]) {
      await page.setViewportSize(size);
      await expectNoOverlap(dialog, page.locator('.workflow-tabs'));
    }
    await look(page, PKG, 'templates-gallery');

    await page.keyboard.press('Enter');
    await expect(dialog).toHaveCount(0);
    await expect(page.locator('.react-flow__node').first()).toBeVisible();
    expect(await zoomOf(page)).toBeLessThanOrEqual(1);
  });

  test('two banners stack inside the canvas and stay dismissed', async ({ editorHost, page }) => {
    editorHost.api({
      '/host_status': hostNotReady,
      '/manager/resolve': resolveWithIssues,
      '/workflow_templates': templateList,
      '/workflow_templates/fastq_qc_pipeline.json': fastqTemplate,
    });
    await editorHost.open();
    await page.keyboard.press('Control+3');
    await page.getByRole('dialog', { name: 'Templates' }).locator('.template-card').first().click();
    const banners = page.locator('.banner-stack .dep-banner');
    await expect(banners).toHaveCount(2, { timeout: 15_000 });

    await page.keyboard.press('Control+2');
    await expect(page.locator('.rail-panel-header').first()).toBeVisible();
    for (const size of [{ width: 1440, height: 900 }, { width: 1024, height: 700 }]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(200);
      await expectNoOverlap(banners.nth(0), banners.nth(1));
      for (let i = 0; i < 2; i++) {
        await expectInside(banners.nth(i), page.locator('.main-canvas'));
        await expectNoOverlap(banners.nth(i), page.locator('.rail-panel-header').first());
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await look(page, PKG, 'banners-with-nodes-panel');

    await searchNodes(page).press('Escape');
    await expect(searchNodes(page)).toHaveCount(0);
    await page.getByRole('button', { name: /^Queue: \d+$/ }).click();
    const runsHeader = page.locator('.runs-drawer-header');
    await expect(runsHeader).toBeVisible();
    await page.setViewportSize({ width: 1024, height: 700 });
    await page.waitForTimeout(200);
    for (let i = 0; i < 2; i++) await expectNoOverlap(banners.nth(i), runsHeader);
    await page.setViewportSize({ width: 1440, height: 900 });
    await look(page, PKG, 'banners-with-runs-drawer');

    await banners.nth(0).getByRole('button', { name: 'Dismiss' }).click();
    await expect(banners).toHaveCount(1);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#bn-boot').waitFor({ state: 'detached' });
    await expect(page.locator('.banner-stack')).toHaveCount(1, { timeout: 15_000 });
    await expect(banners).toHaveCount(1);
    await expect(banners.first()).toContainText('Missing dependencies');
  });

  test('joining a room from an empty tab frames the shared workflow once it arrives', async ({ context, editorHost, page }) => {
    // Far from the origin on both sides: at 100 % with the origin top left, neither is on screen.
    await serveCollabRoom(page, [
      { id: 'left', type: 'string_primitive', position: [-1600, -900] },
      { id: 'right', type: 'sleep', position: [2600, 1500] },
    ]);
    await context.addInitScript(() => {
      localStorage.setItem('bionodulo.settings', JSON.stringify({
        'bionodulo.getting_started.dismissed': true,
        'bionodulo.getting_started.show_on_startup': false,
        'bionodulo.collab.enabled': true,
      }));
      // A local session token: a JWT payload without expiry, checked against /auth/me below.
      localStorage.setItem('bionodulo_auth_token', `e30.${btoa(JSON.stringify({ sub: 'guest-1' }))}.sig`);
    });
    editorHost.api({
      '/object_info': smallCatalog,
      '/auth/me': { user_id: 'guest-1', name: 'Guest' },
      '/collab/rooms/join': { workflow_id: 'room-qc-1', role: 'editor' },
    });
    await editorHost.open('/?workflow=room-qc-1&invite=invite-1');

    const nodes = page.locator('.react-flow__node');
    await expect(nodes).toHaveCount(2, { timeout: 15_000 });
    const pane = page.locator('.react-flow__pane');
    await expect(async () => {
      for (const id of ['left', 'right']) await expectInside(page.locator(`.react-flow__node[data-id="${id}"]`), pane);
    }).toPass({ timeout: 5_000 });
    expect(await zoomOf(page)).toBeLessThanOrEqual(1);
    await look(page, FOLLOW_UP, 'collab-join-framed');
  });

  test('in the hosted editor a template asks before it replaces a workflow with nodes', async ({ editorHost, page }) => {
    editorHost.api({
      '/config': hostedEditorConfig,
      '/me': { id: 'u1', name: 'Cloud User', email: 'cloud@example.com', team: { id: 't1', name: 'Team' } },
      '/object_info': smallCatalog,
      '/workflow_templates': templateList,
      '/workflow_templates/fastq_qc_pipeline.json': fastqTemplate,
    });
    await editorHost.open();
    await addFromLibrary(page, 'string');
    const nodes = page.locator('.react-flow__node');
    await expect(nodes).toHaveCount(1);

    await page.keyboard.press('Control+3');
    const gallery = page.getByRole('dialog', { name: 'Templates' });
    const search = gallery.getByRole('textbox', { name: 'Search templates' });
    await expect(search).toBeFocused();
    await page.keyboard.type('fastq qc');
    await page.keyboard.press('Enter');

    const confirm = replaceDialog(page);
    await expect(confirm).toBeVisible();
    await expect(confirm).toContainText('Loading "FASTQ QC Pipeline" replaces');
    await expect(confirm).toContainText('saves over it in your cloud workspace');
    const cancel = confirm.getByRole('button', { name: 'Cancel' });
    const replace = confirm.getByRole('button', { name: 'Replace workflow' });
    await expect(cancel).toBeFocused();
    for (const size of [{ width: 1440, height: 900 }, { width: 1024, height: 700 }]) {
      await page.setViewportSize(size);
      await expectInside(cancel, confirm);
      await expectInside(replace, confirm);
      await expectNoOverlap(cancel, replace);
      await expectTextNotClipped(replace);
      const [a, b] = [(await cancel.boundingBox())!, (await replace.boundingBox())!];
      expect(Math.abs(a.y - b.y)).toBeLessThanOrEqual(1);
    }
    await look(page, FOLLOW_UP, 'template-replace-confirm');

    // Enter again lands on Cancel: nothing is replaced and the gallery stays open.
    await page.keyboard.press('Enter');
    await expect(confirm).toHaveCount(0);
    await expect(gallery).toBeVisible();
    await expect(search).toBeFocused();
    await expect(nodes).toHaveCount(1);

    await gallery.locator('.template-card').first().click();
    await expect(confirm).toBeVisible();
    await confirm.getByRole('button', { name: 'Replace workflow' }).click();
    await expect(gallery).toHaveCount(0);
    await expect(nodes).toHaveCount(fastqTemplate.nodes.length);
  });

  test('in the hosted editor a template loads at once into an empty workflow', async ({ editorHost, page }) => {
    editorHost.api({
      '/config': hostedEditorConfig,
      '/me': { id: 'u1', name: 'Cloud User', email: 'cloud@example.com', team: { id: 't1', name: 'Team' } },
      '/workflow_templates': templateList,
      '/workflow_templates/fastq_qc_pipeline.json': fastqTemplate,
    });
    await editorHost.open();
    await page.keyboard.press('Control+3');
    const gallery = page.getByRole('dialog', { name: 'Templates' });
    await expect(gallery.getByText('Variant Calling')).toBeVisible();
    await page.keyboard.type('fastq qc');
    await page.keyboard.press('Enter');
    await expect(gallery).toHaveCount(0);
    await expect(replaceDialog(page)).toHaveCount(0);
    await expect(page.locator('.react-flow__node')).toHaveCount(fastqTemplate.nodes.length);
  });

  test('a dismissed dependency banner comes back in the next workflow', async ({ editorHost, page }) => {
    editorHost.api({
      '/object_info': smallCatalog,
      '/manager/resolve': resolveWithIssues,
      '/workflow_templates': templateList,
      '/workflow_templates/fastq_qc_pipeline.json': fastqTemplate,
    });
    await editorHost.open();
    await page.keyboard.press('Control+3');
    await page.getByRole('dialog', { name: 'Templates' }).locator('.template-card').first().click();
    const banner = page.locator('.banner-stack .dep-banner');
    await expect(banner).toHaveCount(1, { timeout: 15_000 });
    await banner.getByRole('button', { name: 'Dismiss' }).click();
    await expect(banner).toHaveCount(0);

    // Workflow B reports the same missing tool in the same environment.
    await page.getByRole('button', { name: 'New workflow tab' }).click();
    await addFromLibrary(page, 'string');
    await expect(banner).toHaveCount(1, { timeout: 15_000 });
    await expect(banner).toContainText('Missing dependencies');
    await expectInside(banner, page.locator('.main-canvas'));
    await look(page, FOLLOW_UP, 'banner-after-switching-workflow');

    // Back in A the dismissal still holds once A has been checked again, and none of it was stored.
    await page.locator('.workflow-tabs .wf-tab', { hasText: 'FASTQ QC Pipeline' }).click();
    await expect(page.locator('.react-flow__node')).toHaveCount(fastqTemplate.nodes.length);
    await page.waitForTimeout(2_600);
    await expect(banner).toHaveCount(0);
    const stored = await page.evaluate(() => localStorage.getItem('bionodulo.banner.dismissed.v1'));
    expect(stored ?? '').not.toContain('deps');
  });

  test('the PNG export downloads a real PNG after "JSON only" is ticked and unticked', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open();
    await addFromLibrary(page, 'string');
    await page.keyboard.press('Control+E');
    const dialog = page.getByRole('dialog', { name: 'Export workflow' });
    const jsonOnly = dialog.getByLabel('JSON only (skip PNG wrapper)');
    await jsonOnly.check();
    await expect(dialog.locator('textarea')).toBeVisible();
    await jsonOnly.uncheck();
    await expect(dialog.locator('textarea')).toHaveCount(0);

    const download = page.waitForEvent('download');
    await dialog.getByRole('button', { name: 'Download PNG' }).first().click();
    const file = await download;
    expect(file.suggestedFilename()).toMatch(/\.png$/);
    const bytes = readFileSync((await file.path())!);
    expect(Array.from(bytes.subarray(0, 4))).toEqual([0x89, 0x50, 0x4e, 0x47]);
  });

  test('the welcome dialog says only true things and starts on its button', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': smallCatalog });
    await editorHost.open();
    await page.keyboard.press('Control+K');
    await page.getByRole('textbox', { name: 'Search commands' }).fill('Getting Started');
    await page.getByRole('option', { name: /Open Getting Started/ }).first().click();
    const dialog = page.locator('.getting-started-modal');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Close' })).toBeFocused();
    for (const tab of ['Welcome', 'Resources']) {
      await dialog.getByRole('button', { name: tab, exact: true }).click();
      const text = await dialog.innerText();
      for (const lie of ['Double-click a node to configure', 'Ctrl+`', 'In-App Help', 'Hide on startup']) {
        expect(text).not.toContain(lie);
      }
    }
    await dialog.getByRole('button', { name: 'Welcome', exact: true }).click();
    await expectTextNotClipped(dialog.getByRole('combobox', { name: 'Language' }));
    for (const item of await dialog.locator('li').all()) await expectInside(item, dialog);
    await look(page, PKG, 'welcome-dialog');
  });

  test('fonts never block first paint and the editor boots without them', async ({ editorHost, page }) => {
    await page.route('https://fonts.googleapis.com/**', route => route.abort());
    await page.route('https://fonts.gstatic.com/**', route => route.abort());
    await editorHost.open();
    const html = await (await page.request.get('/')).text();
    expect(html).not.toMatch(/<link[^>]+rel="stylesheet"[^>]+fonts\.googleapis/);
    await expect(page.locator('link[rel="stylesheet"][href^="https://fonts.googleapis.com/"]')).toHaveCount(1);
    await expect(page.locator('.react-flow__pane')).toBeVisible();
  });
});

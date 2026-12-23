import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page, Request, TestInfo } from '@playwright/test';
import { catalog, expect, test } from '../fixtures';
import { expectInside, resizeTo, settled } from './look';

// A workflow file somebody sent: nodes without a position get one, and with
// "On change" nothing in it runs before Run was pressed.

const OUT = fileURLToPath(new URL('../../test-results/ux/CP-118/', import.meta.url));
const nodes = (page: Page) => page.locator('.react-flow__node');
const tabs = (page: Page) => page.getByRole('tablist', { name: 'Open workflows' }).getByRole('tab');
const message = (page: Page) => page.locator('.island > .island-peek');
const crashed = (page: Page) => page.getByText(/Canvas panel crashed/);

const node = (id: string, type: string, more: Record<string, unknown> = {}) => ({ id, type, params: {}, ...more });
const workflow = (name: string, held: unknown[]) => ({
  version: '2.0', app: 'bionodulo', name, description: '', edges: [], outputs: {}, parameters: [], nodes: held,
});
/** Steps of different heights, some with a position that is none, and one with its place. */
const bareNodes = () => [
  node('kept', 'string_primitive', { position: [120, 80], params: { value: 'kept' } }),
  node('trim', 'fastp'), node('qc', 'fastqc', { position: [5] }), node('align', 'bwa_mem', { position: ['x', 1] }),
  node('sort', 'samtools_sort', { position: null }), node('call', 'bcftools_call'), node('note', 'note', { params: { text: 'Written by a script' } }),
];

/** Drops a file on the canvas through the browser's own handling of dragged files. */
async function drop(page: Page, info: TestInfo, name: string, content: unknown) {
  const file = info.outputPath(name);
  writeFileSync(file, JSON.stringify(content));
  const box = (await page.locator('.main-canvas').boundingBox())!;
  const at = { x: box.x + box.width / 2, y: box.y + box.height * 0.7 };
  const devtools = await page.context().newCDPSession(page);
  for (const type of ['dragEnter', 'dragOver', 'drop'] as const) {
    await devtools.send('Input.dispatchDragEvent', { type, ...at, data: { items: [], files: [file], dragOperationsMask: 1 } });
  }
}

async function importThroughDialog(page: Page, content: unknown) {
  await page.keyboard.press('Control+i');
  const dialog = page.getByRole('dialog', { name: 'Import workflow' });
  await dialog.getByRole('textbox', { name: 'Workflow source' }).fill(JSON.stringify(content));
  await dialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect(dialog).toHaveCount(0);
}

/** Which drawn nodes share a point of the canvas, by id. */
const overlapping = (page: Page) => nodes(page).evaluateAll(drawn => {
  const boxes = drawn.map(el => [el.getAttribute('data-id'), el.getBoundingClientRect()] as const);
  return boxes.flatMap(([id, a], at) => boxes.slice(at + 1)
    .filter(([, b]) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom)
    .map(([other]) => `${id}/${other}`));
});
/** Where the canvas draws each node, by id. */
const drawnAt = (page: Page) => nodes(page).evaluateAll(drawn => Object.fromEntries(
  drawn.map(el => [el.getAttribute('data-id'), (el as HTMLElement).style.transform]),
));

test.beforeEach(async ({ editorHost }) => {
  editorHost.api({ '/object_info': catalog });
});

for (const how of ['dropped on the canvas', 'opened through the dialog'] as const) {
  test(`a file with nodes without a position, ${how}, shows them all side by side, also after a reload`, async ({ editorHost, page }, info) => {
    await editorHost.open('/');
    const file = workflow('From a script', bareNodes());
    if (how === 'dropped on the canvas') await drop(page, info, 'script.json', file);
    else await importThroughDialog(page, file);
    await expect(nodes(page)).toHaveCount(file.nodes.length);
    await expect(message(page)).toContainText('6 nodes had no position in the file');
    await expect(message(page)).toContainText('"Arrange nodes" lays out the level on screen.');
    await settled(page);
    expect(await overlapping(page)).toEqual([]);
    const before = await drawnAt(page);
    expect(before.kept).toContain('translate(120px, 80px)');

    // Stored a moment after it opened.
    await expect.poll(() => page.evaluate(() => localStorage.getItem('bionodulo.local.workflows') ?? '')).toContain('From a script');
    await page.reload();
    await expect(nodes(page)).toHaveCount(file.nodes.length);
    expect(await drawnAt(page)).toEqual(before);
    await expect(crashed(page)).toHaveCount(0);
  });
}

test('nodes without a position inside a subgraph are there when it is entered', async ({ editorHost, page }) => {
  await editorHost.open('/');
  await importThroughDialog(page, workflow('Nested', [
    node('sub', 'subgraph', { position: [0, 0], ui: { title: 'Inside' }, params: { workflow: { nodes: bareNodes().slice(1), edges: [] }, input_ports: [], output_ports: [] } }),
  ]));
  await expect(message(page)).toContainText('6 nodes had no position in the file');
  await nodes(page).first().locator('.bio-node-header').click({ button: 'right' });
  await page.getByRole('menu').first().getByRole('menuitem', { name: /Enter subgraph/ }).click();
  await expect(page.locator('.subgraph-breadcrumb')).toContainText('Inside');
  // The nodes and the two panels of the subgraph's ports.
  await expect(nodes(page)).toHaveCount(6 + 2);
  await expect(crashed(page)).toHaveCount(0);
  await settled(page);
  expect(await overlapping(page)).toEqual([]);
});

test('a stored tab that holds a node without a position opens, without a word about it', async ({ editorHost, page, context }) => {
  await context.addInitScript(record => localStorage.setItem('bionodulo.local.workflows', JSON.stringify(record)), {
    version: 1, activeIndex: 0, workflows: [{ ...workflow('Stored before', bareNodes()), id: 'stored' }],
  });
  await editorHost.open('/');
  await expect(nodes(page)).toHaveCount(bareNodes().length);
  await expect(crashed(page)).toHaveCount(0);
  await expect(message(page)).toHaveCount(0);
  await expect(tabs(page)).toHaveCount(1);
});

test('with "On change", a file runs nothing before Run was pressed', async ({ editorHost, page, context }) => {
  const sent: string[] = [];
  editorHost.api({
    '/manager/resolve': {
      missing_nodes: [], missing_packages: [], missing_r_packages: [], missing_executables: [], required_packages: [], errors: [],
      env_id: 'env', env_ready: true, execution_ready: true, installable: true, has_issues: false, summary: '',
    },
    '/runs': (request: Request) => {
      if (request.method() !== 'POST') return {};
      sent.push(request.postData() ?? '');
      return { run_id: `run-${sent.length}`, status: 'pending' };
    },
  });
  await context.addInitScript(() => localStorage.setItem('bionodulo.queueMode', 'change'));
  await editorHost.open('/');
  await importThroughDialog(page, workflow('Theirs', [
    node('value', 'string_primitive', { position: [0, 0], params: { value: 'x' } }),
    node('cmd', 'generic_command', { position: [400, 0], params: { command: 'echo theirs' } }),
  ]));
  await expect(nodes(page)).toHaveCount(2);
  const field = page.locator('.react-flow__node[data-id="value"]').locator('textarea, input').first();
  const edit = async (text: string) => { await field.fill(text); await field.blur(); };
  await edit('mine');
  await page.waitForTimeout(4000);
  expect(sent).toEqual([]);
  await expect(page.locator('.run-mode-chip')).toContainText('paused');
  await expect(page.locator('.run-mode-chip')).toHaveAttribute('title', /content that was not made here \(from a file, a link,/);

  await page.locator('button.run-split-main').click();
  await expect.poll(() => sent.length).toBe(1);
  await expect(page.locator('.run-mode-chip')).not.toContainText('paused');
  await edit('mine again');
  await expect.poll(() => sent.length, { timeout: 10_000 }).toBe(2);
  expect(sent[1]).toContain('mine again');
});

for (const palette of ['light', 'dark'] as const) {
  test(`how a file without positions looks (${palette})`, async ({ editorHost, page, context }, info) => {
    mkdirSync(OUT, { recursive: true });
    await context.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette);
    await editorHost.open('/');
    await resizeTo(page, { width: 1280, height: 800 });
    await drop(page, info, 'script.json', workflow('From a script', bareNodes()));
    await expect(message(page)).toContainText('6 nodes had no position in the file');
    await settled(page);
    // The frame that says a file is taken can stay for a second after the first drop.
    await expect(page.locator('.main-canvas')).not.toHaveAttribute('data-file-drop');
    await page.screenshot({ path: `${OUT}placed-${palette}-1280x800.png` });
    for (const drawn of await nodes(page).all()) await expectInside(drawn, page.locator('.main-canvas'));
  });
}

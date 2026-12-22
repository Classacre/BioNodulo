import { mkdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { catalog, expect, test } from '../fixtures';
import { resizeTo, VIEWPORTS } from './look';
import { mutedPixels, openExport, openTemplate, pictureNodes, readTemplate, serve, type TemplateFile, type TemplateNode } from './pictures';

// The size of the exported picture: as large as the names of its nodes need,
// said in the dialog next to Resolution, and what the larger file costs.

const OUT = fileURLToPath(new URL('../../test-results/ux/CP-112/', import.meta.url));

/** `count` nodes of the catalogue in a grid, 300 x 360 px apart, linked in a chain. */
function grid(count: number): TemplateFile {
  const types = Object.keys(catalog).filter(id => !['group', 'note', 'reroute', 'subgraph'].includes(id)).slice(0, 400);
  const columns = Math.ceil(Math.sqrt(count * 1.6));
  const nodes = Array.from({ length: count }, (_, i): TemplateNode => ({
    id: `n${i}`, type: types[(i * 37) % types.length], position: [(i % columns) * 300, Math.floor(i / columns) * 360], params: {},
  }));
  const edges = nodes.slice(1).map((node, i) => ({ id: `e${i}`, from: { node: nodes[i].id, output: 'out' }, to: { node: node.id, input: 'x' } }));
  return { version: '2.0', app: 'bionodulo', name: `${count} nodes`, description: '', groups: [], nodes, edges };
}

interface SavedPicture { width: number; height: number; workflow: TemplateFile; bytes: Buffer; bytesWithoutWorkflow: number }

/** Presses Download and reads the file: its size from IHDR, and the workflow from its tEXt chunk. */
async function download(page: Page, keepAs?: string): Promise<SavedPicture> {
  const saved = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download .png' }).click();
  const file = await saved;
  const bytes = readFileSync(await file.path());
  if (keepAs) await file.saveAs(`${OUT}${keepAs}.png`);
  let workflow: TemplateFile | null = null;
  let chunkSize = 0;
  for (let at = 8; at < bytes.length; at += bytes.readUInt32BE(at) + 12) {
    const length = bytes.readUInt32BE(at);
    if (bytes.toString('latin1', at + 4, at + 8) !== 'tEXt') continue;
    chunkSize += length + 12;
    const text = bytes.toString('utf8', at + 8, at + 8 + length);
    workflow = JSON.parse(text.slice(text.indexOf('\0') + 1)).workflow;
  }
  expect(workflow, 'the file carries the workflow').not.toBeNull();
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20), workflow: workflow!, bytes, bytesWithoutWorkflow: bytes.length - chunkSize };
}

const sizeLine = (page: Page) => page.locator('.export-options output');
const sizeOf = ({ width, height }: { width: number; height: number }) => `${width}x${height}`;

async function setResolution(page: Page, share: number) {
  await page.getByRole('slider').fill(String(share));
  await expect(page.locator('.export-option-value').first()).toHaveText(`${Math.round(share * 100)}%`);
}

async function jsonOf(page: Page): Promise<TemplateFile> {
  await page.getByRole('tab', { name: 'JSON' }).click();
  await expect(page.locator('.export-text')).toHaveValue(/"nodes"/);
  return JSON.parse(await page.locator('.export-text').inputValue()) as TemplateFile;
}

for (const { id, size, rows } of [
  { id: 'synthetic_biology_design_simulation', size: '589x368', rows: true },
  { id: 'rna_seq_pipeline', size: '1987x1242', rows: true },
  { id: 'robust_designer', size: '2355x1472', rows: false },
]) {
  test(`the picture of ${id} has the size the dialog says, ${size}${rows ? ', with every name' : ''}`, async ({ editorHost, page }) => {
    mkdirSync(OUT, { recursive: true });
    const workflow = readTemplate(id);
    serve(editorHost, { [id]: workflow });
    await openTemplate(editorHost, page, id, workflow);
    for (const viewport of VIEWPORTS) {
      await resizeTo(page, viewport);
      await openExport(page);
      await expect(sizeLine(page)).toHaveText(`${size.replace('x', ' × ')} pixels`);
      await page.screenshot({ path: `${OUT}dialog-${viewport.width}-${id}.png` });
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-content')).toHaveCount(0);
    }
    await openExport(page);
    const file = await download(page, id);
    expect(sizeOf(file)).toBe(size);

    const picture = await pictureNodes(page, workflow);
    if (!rows) {
      expect(picture.nodes).toEqual([]);
      return;
    }
    expect(picture.nodes).toHaveLength(workflow.nodes.filter(node => !['note', 'group', 'reroute'].includes(node.type)).length);
    for (const node of picture.nodes) {
      expect(node.marks).toBe(0);
      expect(node.left.length + node.right.length).toBeGreaterThan(0);
      expect(node.fontSize * 0.92).toBeGreaterThanOrEqual(9);
    }
    const src = `data:image/png;base64,${file.bytes.toString('base64')}`;
    for (const count of await mutedPixels(page, src, picture.nodes.map(node => node.body), picture.width)) {
      expect(count, 'pixels of names in a body').toBeGreaterThan(0);
    }
  });
}

test('Resolution makes the file smaller, never larger, and the preview stays where it is', async ({ editorHost, page }) => {
  const workflow = readTemplate('rna_seq_pipeline');
  serve(editorHost, { rna: workflow });
  await openTemplate(editorHost, page, 'rna', workflow);
  await openExport(page);
  const frame = (await page.locator('.export-image').boundingBox())!;
  for (const [share, size, tier] of [
    [1, '2160x1350', 'names'], [0.9, '1944x1215', 'names'], [0.85, '1836x1148', 'marks'], [0.5, '1080x675', 'marks'],
  ] as const) {
    await setResolution(page, share);
    await expect(sizeLine(page)).toHaveText(`${size.replace('x', ' × ')} pixels`);
    expect(sizeOf(await download(page))).toBe(size);
    const { nodes } = await pictureNodes(page, workflow, share);
    expect(nodes.length).toBeGreaterThan(0);
    for (const node of nodes) {
      expect(node.left.length + node.right.length > 0).toBe(tier === 'names');
      expect(node.marks > 0).toBe(tier === 'marks');
    }
    const box = (await page.locator('.export-image').boundingBox())!;
    for (const side of ['x', 'y', 'width', 'height'] as const) {
      expect(Math.abs(box[side] - frame[side]), `${side} of the preview at ${share}`).toBeLessThanOrEqual(1);
    }
  }
});

for (const [language, pixels] of [['en', 'pixels'], ['es', 'píxeles']] as const) {
  test(`the options stay on one line with the size beside them (${language})`, async ({ editorHost, page, context }) => {
    await context.addInitScript(name => localStorage.setItem('bionodulo.language', name), language);
    const workflow = readTemplate('rna_seq_pipeline');
    serve(editorHost, { rna: workflow });
    await openTemplate(editorHost, page, 'rna', workflow);
    mkdirSync(OUT, { recursive: true });
    for (const viewport of VIEWPORTS) {
      await resizeTo(page, viewport);
      await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
      await page.keyboard.press('Control+e');
      await expect(sizeLine(page)).toHaveText(`1987 × 1242 ${pixels}`);
      await page.waitForTimeout(400);
      const items = await page.locator('.export-options > *').evaluateAll(elements => elements.map(element => {
        const box = element.getBoundingClientRect();
        return { left: box.left, right: box.right, middle: box.top + box.height / 2, lines: element.getClientRects().length };
      }));
      expect(items).toHaveLength(3);
      items.slice(1).forEach((item, index) => {
        expect(item.left).toBeGreaterThan(items[index].right);
        expect(Math.abs(item.middle - items[index].middle)).toBeLessThanOrEqual(2);
      });
      const text = await sizeLine(page).evaluate(element => {
        const range = document.createRange();
        range.selectNodeContents(element);
        return range.getBoundingClientRect().height;
      });
      expect(text, 'the size is one line of text').toBeLessThan(24);
      await page.screenshot({ path: `${OUT}options-${viewport.width}-${language}.png` });
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-content')).toHaveCount(0);
    }
  });
}

test('the largest picture opens again as the workflow it was made of', async ({ editorHost, page }) => {
  test.setTimeout(60_000);
  const workflow = readTemplate('robust_designer');
  serve(editorHost, { robust: workflow });
  await openTemplate(editorHost, page, 'robust', workflow);
  await openExport(page);
  const file = await download(page);
  expect(sizeOf(file)).toBe('2355x1472');
  const json = await jsonOf(page);
  expect(json.nodes).toHaveLength(workflow.nodes.length);
  expect(file.workflow.nodes).toEqual(json.nodes);
  expect(file.workflow.edges).toEqual(json.edges);

  await page.evaluate(() => { localStorage.clear(); });
  await editorHost.open('/');
  await expect(page.locator('.react-flow__node')).toHaveCount(0);
  await page.keyboard.press('Control+i');
  await page.getByRole('dialog', { name: 'Import workflow' }).locator('input[type=file]')
    .setInputFiles({ name: 'robust.png', mimeType: 'image/png', buffer: file.bytes });
  await expect(page.getByRole('dialog', { name: 'Import workflow' })).toHaveCount(0);
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  await openExport(page);
  const opened = await jsonOf(page);
  expect(opened.nodes).toEqual(json.nodes);
  expect(opened.edges).toEqual(json.edges);
});

for (const [name, workflow, limit] of [
  ['robust_designer', readTemplate('robust_designer'), 512],
  ['rna_seq_pipeline', readTemplate('rna_seq_pipeline'), 512],
  // Its links, many of them across the whole picture, are over a third of the file.
  ['200 linked nodes', grid(200), 768],
] as const) {
  test(`a change of an option is drawn again at once, into a file of moderate size: ${name}`, async ({ editorHost, page }) => {
    test.setTimeout(60_000);
    serve(editorHost, { workflow });
    await openTemplate(editorHost, page, 'workflow', workflow);
    await openExport(page);
    await setResolution(page, 1);
    await expect(sizeLine(page)).toHaveText(/ × /);
    // From the click until the new picture is on screen and can be saved.
    const times = await page.evaluate(async () => {
      const box = document.querySelector<HTMLInputElement>('.export-options input[type="checkbox"]')!;
      const save = document.querySelector<HTMLButtonElement>('.export-dialog .btn-primary')!;
      const image = document.querySelector<HTMLImageElement>('.export-image')!;
      const measured: number[] = [];
      for (let run = 0; run < 5; run += 1) {
        const before = image.src;
        const start = performance.now();
        box.click();
        while (save.disabled || image.src === before || !image.complete) await new Promise(resolve => { setTimeout(resolve, 0); });
        measured.push(performance.now() - start);
      }
      return measured.sort((a, b) => a - b);
    });
    await page.getByLabel('Transparent background').setChecked(false);
    await expect(page.getByRole('button', { name: 'Download .png' })).toBeEnabled();
    const { bytesWithoutWorkflow } = await download(page);
    console.log(`${name}: ${times.map(time => time.toFixed(0)).join(' ')} ms, ${bytesWithoutWorkflow} bytes without the workflow`);
    expect(times[2], 'the median of five changes, in milliseconds').toBeLessThanOrEqual(1000);
    expect(bytesWithoutWorkflow).toBeLessThanOrEqual(limit * 1024);
  });
}

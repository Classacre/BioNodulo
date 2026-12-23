import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { CDPSession, Page, TestInfo } from '@playwright/test';
import { catalog, expect, test } from '../fixtures';
import { expectInside, resizeTo, settled } from './look';
import { openExport, openTemplate, readTemplate, serve, type TemplateFile } from './pictures';

// Files from the desktop dropped on the editor. The drags are sent through the
// DevTools protocol, which runs the browser's own handling of a dropped file:
// one the page does not take opens in a browser tab of its own. A drop event
// made in the page would never show that.

const OUT = fileURLToPath(new URL('../../test-results/ux/CP-113/', import.meta.url));
const TEMPLATE = 'synthetic_biology_design_simulation';

type Point = { x: number; y: number };

async function dragger(page: Page) {
  const devtools: CDPSession = await page.context().newCDPSession(page);
  const send = async (type: 'dragEnter' | 'dragOver' | 'drop', { x, y }: Point, files: string[]) => {
    await devtools.send('Input.dispatchDragEvent', { type, x, y, data: { items: [], files, dragOperationsMask: 1 } });
  };
  return {
    /** Brings the files over the page and rests at `at`. */
    async over(at: Point, ...files: string[]) {
      await send('dragEnter', at, files);
      await send('dragOver', at, files);
    },
    async drop(at: Point, ...files: string[]) {
      await send('dragEnter', at, files);
      await send('dragOver', at, files);
      await send('drop', at, files);
    },
  };
}

const canvas = (page: Page) => page.locator('.main-canvas');
const nodes = (page: Page) => page.locator('.react-flow__node');
const tabs = (page: Page) => page.getByRole('tablist', { name: 'Open workflows' }).getByRole('tab');
const message = (page: Page) => page.locator('.island > .island-peek');

/** A point of the canvas nothing floats over. */
async function onCanvas(page: Page): Promise<Point> {
  const box = (await canvas(page).boundingBox())!;
  return { x: box.x + box.width / 2, y: box.y + box.height * 0.7 };
}

async function middleOf(page: Page, selector: string): Promise<Point> {
  const box = (await page.locator(selector).first().boundingBox())!;
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

function fileWith(info: TestInfo, name: string, content: string | Buffer): string {
  const path = info.outputPath(name);
  writeFileSync(path, content);
  return path;
}

function workflowFile(name: string, count = 3): TemplateFile {
  return {
    version: '2.0', app: 'bionodulo', name, description: '', edges: [], outputs: {}, parameters: [],
    nodes: Array.from({ length: count }, (_, i) => ({ id: `n${i}`, type: 'string_primitive', position: [i * 320, 0], params: { value: `${i}` } })),
  };
}

/** What makes two workflows the same work: the nodes with their values and places, and the links. */
const work = (workflow: TemplateFile) => ({
  nodes: workflow.nodes.map(({ id, type, position, params }) => ({ id, type, position, params })),
  edges: (workflow.edges as Array<{ from: unknown; to: unknown }>).map(({ from, to }) => ({ from, to })),
});

async function savedExport(page: Page, extension: '.png' | '.json', path: string) {
  await page.getByRole('tab', { name: extension === '.png' ? 'Image' : 'JSON', exact: true }).click();
  const saved = page.waitForEvent('download');
  await page.getByRole('button', { name: `Download ${extension}` }).click();
  await (await saved).saveAs(path);
  return path;
}

/** Nothing opened: no browser tab, no editor tab, no message, no frame, and the editor is still there. */
async function expectNothingOpened(page: Page) {
  // A browser tab the drop opened shows within a moment.
  await page.waitForTimeout(500);
  expect(page.context().pages()).toHaveLength(1);
  expect(new URL(page.url()).protocol).toBe('http:');
  await expect(tabs(page)).toHaveCount(1);
  await expect(nodes(page)).toHaveCount(0);
  await expect(message(page)).toHaveCount(0);
  await expect(canvas(page)).not.toHaveAttribute('data-file-drop');
}

test.beforeEach(async ({ editorHost }) => {
  editorHost.api({ '/object_info': catalog });
});

for (const extension of ['.png', '.json'] as const) {
  test(`an exported ${extension} dropped on the canvas opens as the workflow it was made of`, async ({ editorHost, page }, info) => {
    const template = readTemplate(TEMPLATE);
    serve(editorHost, { [TEMPLATE]: template });
    await openTemplate(editorHost, page, TEMPLATE, template);
    await openExport(page);
    const json = await savedExport(page, '.json', info.outputPath('reference.json'));
    const original = JSON.parse(readFileSync(json, 'utf8')) as TemplateFile;
    const file = extension === '.json' ? json : await savedExport(page, '.png', info.outputPath('workflow.png'));

    await page.evaluate(() => { localStorage.clear(); });
    await editorHost.open('/');
    await expect(nodes(page)).toHaveCount(0);
    await expect(tabs(page)).toHaveCount(1);
    await (await dragger(page)).drop(await onCanvas(page), file);

    await expect(nodes(page)).toHaveCount(template.nodes.length);
    await expect(tabs(page)).toHaveCount(2);
    await expect(message(page)).toContainText('Workflow opened');
    expect(page.context().pages()).toHaveLength(1);
    await settled(page);
    await openExport(page);
    const opened = JSON.parse(readFileSync(await savedExport(page, '.json', info.outputPath('opened.json')), 'utf8')) as TemplateFile;
    expect(opened.name).toBe(original.name);
    expect(work(opened)).toEqual(work(original));
    expect(opened.edges.length).toBeGreaterThan(0);
  });
}

for (const [place, selector] of [
  ['the top bar', '.topbar'], ['the rail', '.left-rail'], ['a workflow tab', '.workflow-tabs-strip .wf-tab'], ['the strip beside the tabs', '.workflow-tabs'],
] as const) {
  test(`a file dropped on ${place} opens nothing, in the editor or the browser`, async ({ editorHost, page }, info) => {
    await editorHost.open('/');
    const file = fileWith(info, 'workflow.json', JSON.stringify(workflowFile('Beside')));
    const at = await middleOf(page, selector);
    const drag = await dragger(page);
    await drag.over(at, file);
    await expect(page.locator('html')).toHaveAttribute('data-file-drag');
    await expect(canvas(page)).not.toHaveAttribute('data-file-drop');
    await drag.drop(at, file);
    await expectNothingOpened(page);
    await expect(page.locator('html')).not.toHaveAttribute('data-file-drag');
  });
}

test('a data file gets a message that says where data files go', async ({ editorHost, page }, info) => {
  await editorHost.open('/');
  await (await dragger(page)).drop(await onCanvas(page), fileWith(info, 'samples.csv', 'a,b\n1,2\n'));
  await expect(message(page)).toContainText('The file was not opened');
  await expect(message(page)).toContainText('"samples.csv": Only workflow files open here. Put data files into the workspace folder');
  await expect(tabs(page)).toHaveCount(1);
  expect(page.context().pages()).toHaveLength(1);
});

test('a Nextflow file opens the Import dialog with its text and format', async ({ editorHost, page }, info) => {
  await editorHost.open('/');
  const source = 'process align {\n  script:\n  "bwa mem ref reads > out.bam"\n}\n';
  await (await dragger(page)).drop(await onCanvas(page), fileWith(info, 'main.nf', source));
  const dialog = page.getByRole('dialog', { name: 'Import workflow' });
  await expect(dialog.getByRole('textbox', { name: 'Workflow source' })).toHaveValue(source);
  await expect(dialog.getByRole('button', { name: 'Nextflow' })).toHaveAttribute('aria-pressed', 'true');
  await expect(dialog.getByRole('button', { name: 'Import', exact: true })).toBeEnabled();
  await expect(tabs(page)).toHaveCount(1);
});

test('the Import dialog keeps the file dropped on its file field; its backdrop takes none', async ({ editorHost, page }, info) => {
  await editorHost.open('/');
  const text = JSON.stringify(workflowFile('In the field'));
  const file = fileWith(info, 'workflow.json', text);
  await page.keyboard.press('Control+i');
  const dialog = page.getByRole('dialog', { name: 'Import workflow' });
  await expect(dialog.locator('input[type=file]')).toBeVisible();
  // The dialog scales in for 150 ms.
  await page.waitForTimeout(400);
  const drag = await dragger(page);
  await drag.drop(await middleOf(page, '.modal-content input[type=file]'), file);
  await expect(dialog.getByRole('textbox', { name: 'Workflow source' })).toHaveValue(text);

  const box = (await dialog.boundingBox())!;
  await drag.drop({ x: box.x - 40, y: box.y + box.height / 2 }, file);
  await expectNothingOpened(page);
  await expect(dialog).toBeVisible();
});

test('a report frame does not take a file that came over the page', async ({ editorHost, page }, info) => {
  await editorHost.open('/');
  const file = fileWith(info, 'workflow.json', JSON.stringify(workflowFile('On a frame')));
  await page.evaluate(() => {
    // As the previews show a report: a frame that fills a panel over the page.
    const panel = document.createElement('div');
    panel.style.cssText = 'position:fixed;inset:200px;z-index:9999;background:#fff';
    panel.innerHTML = '<iframe id="report" sandbox="allow-scripts" srcdoc="<p>report</p>" style="width:100%;height:100%;border:0"></iframe>';
    document.body.append(panel);
  });
  const drag = await dragger(page);
  await drag.over(await middleOf(page, '.topbar'), file);
  await expect(page.locator('html')).toHaveAttribute('data-file-drag');
  await drag.drop(await middleOf(page, '#report'), file);
  await expectNothingOpened(page);
  // The frame takes the pointer again, at the latest a second after the drag.
  await expect(page.locator('#report')).toHaveCSS('pointer-events', 'auto');
});

for (const palette of ['light', 'dark'] as const) {
  test(`the frame that says a file is taken, on an empty canvas and over a workflow (${palette})`, async ({ editorHost, page, context }, info) => {
    mkdirSync(OUT, { recursive: true });
    await context.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette);
    await editorHost.open('/');
    const file = fileWith(info, 'workflow.json', JSON.stringify(workflowFile('Under the frame', 6)));
    const drag = await dragger(page);
    const hint = 'Drop to open the workflow';
    for (const state of ['empty', 'workflow', 'beside-panel']) {
      if (state === 'beside-panel') {
        // A window this narrow draws the panel over the canvas: the frame is beside it.
        await resizeTo(page, { width: 1024, height: 700 });
        await page.locator('.left-rail').getByRole('button', { name: 'Files' }).click();
        await expect(page.locator('.rail-panel')).toBeVisible();
        await settled(page);
      }
      const at = await onCanvas(page);
      await drag.over(at, file);
      await expect(canvas(page)).toHaveAttribute('data-file-drop', hint);
      // Kept over the canvas while the picture is taken: the frame goes a second after the last event.
      await drag.over(at, file);
      await page.screenshot({ path: `${OUT}frame-${state}-${palette}.png` });
      await expect(canvas(page)).not.toHaveAttribute('data-file-drop');
      if (state === 'empty') {
        await drag.drop(at, file);
        await expect(nodes(page)).toHaveCount(6);
        await expectInside(nodes(page).first(), canvas(page));
      }
    }
  });
}

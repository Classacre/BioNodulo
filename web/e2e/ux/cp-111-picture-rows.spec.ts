import { mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { resizeTo, VIEWPORTS } from './look';

// The picture of a workflow: the export names each node's ports and parameters
// as the canvas does where they are large enough to read, and the recent and
// template cards, which are too small for that, keep their plain nodes.

const OUT = fileURLToPath(new URL('../../test-results/ux/CP-111/', import.meta.url));
const TEMPLATES_DIR = new URL('../../../templates/', import.meta.url);

interface TemplateNode { id: string; type: string; position: [number, number]; params?: Record<string, unknown>; ui?: { title?: string } }
interface TemplateFile { name: string; nodes: TemplateNode[]; edges: unknown[]; [key: string]: unknown }

const readTemplate = (id: string) => JSON.parse(readFileSync(new URL(`${id}.json`, TEMPLATES_DIR), 'utf8')) as TemplateFile;

/** Two linked nodes side by side, as a person's first workflow. */
const TWO_NODES: TemplateFile = {
  version: '2.0', app: 'bionodulo', name: 'Two nodes', description: '', groups: [],
  nodes: [
    { id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { title: 'FastQC' } },
    { id: 'report', type: 'multiqc', position: [300, 0], params: {}, ui: { title: 'MultiQC' } },
  ],
  edges: [{ id: 'e', from: { node: 'qc', output: 'report_dir' }, to: { node: 'report', input: 'reports' } }],
};

function serve(editorHost: EditorHost, files: Record<string, TemplateFile>, withPictures = false) {
  editorHost.api({
    '/object_info': catalog,
    '/workflow_templates': {
      templates: Object.entries(files).map(([id, workflow]) => ({
        id, filename: `${id}.json`, name: workflow.name, description: '', category: 'Testing', tags: [], tools: [],
        node_count: workflow.nodes.length,
        thumbnail_url: withPictures ? `/api/workflow_templates/${id}.json/thumbnail.png` : null,
      })),
    },
    ...Object.fromEntries(Object.entries(files).map(([id, workflow]) => [`/workflow_templates/${id}.json`, workflow])),
  });
}

async function openTemplate(editorHost: EditorHost, page: Page, id: string, workflow: TemplateFile) {
  await editorHost.open(`/?template=${id}`);
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  await page.evaluate(() => document.fonts.ready);
}

async function openExport(page: Page) {
  await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
  await page.keyboard.press('Control+e');
  await expect(page.getByRole('dialog', { name: 'Export workflow' })).toBeVisible();
  await expect(page.locator('.export-image')).toBeVisible();
  // The dialog scales in for 150 ms.
  await page.waitForTimeout(400);
}

async function shoot(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: `${OUT}${name}.png` });
}

interface PictureNode { left: string[]; right: string[]; marks: number; fontSize: number; body: { x: number; y: number; width: number; height: number } }

/** What the picture the export shows is made of: the same renderer, workflow, catalogue, colours and Resolution. */
async function pictureNodes(page: Page, workflow: TemplateFile): Promise<PictureNode[]> {
  return page.evaluate(async source => {
    const load = (path: string) => import(/* @vite-ignore */ path);
    const { workflowPicture, appThumbnailTheme } = await load('/src/utils/workflowPicture.ts');
    const { normalizeObjectInfo } = await load('/src/hooks/data/useObjectInfo.ts');
    const objectInfo = normalizeObjectInfo(await (await fetch('/api/object_info')).json());
    const url: string = workflowPicture(source, { objectInfo, theme: appThumbnailTheme(), quality: 0.92 });
    const svg = new DOMParser().parseFromString(decodeURIComponent(url.slice(url.indexOf(',') + 1)), 'image/svg+xml');
    return [...svg.querySelectorAll('.node-rows')].map(group => {
      const texts = [...group.querySelectorAll('text')];
      const body = group.previousElementSibling!.previousElementSibling!;
      const number = (name: string) => Number(body.getAttribute(name));
      return {
        left: texts.filter(text => !text.getAttribute('text-anchor')).map(text => text.textContent ?? ''),
        right: texts.filter(text => text.getAttribute('text-anchor') === 'end').map(text => text.textContent ?? ''),
        marks: group.querySelectorAll('circle, rect').length,
        fontSize: Number(group.getAttribute('font-size')),
        body: { x: number('x'), y: number('y'), width: number('width'), height: number('height') },
      };
    });
  }, workflow as never);
}

/** The labels the canvas shows on each node, by the node's title. */
async function canvasLabels(page: Page): Promise<Record<string, { left: string[]; right: string[] }>> {
  return page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.bio-node')].map(node => {
    const words = (selector: string) => [...node.querySelectorAll(selector)].map(item => item.textContent ?? '');
    return [node.querySelector('.bio-node-title')?.textContent ?? '', {
      left: words('.bio-node-port-in .bio-node-port-label, .bio-widget-label, .bio-params-toggle > span'),
      right: words('.bio-node-port-out .bio-node-port-label'),
    }];
  })));
}

/** How many pixels of the shown preview are in the muted colour inside each of these bodies, below the header. */
async function mutedPixels(page: Page, bodies: PictureNode['body'][]): Promise<number[]> {
  return page.evaluate(async rects => {
    const image = new Image();
    image.src = document.querySelector<HTMLImageElement>('.export-image')!.src;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const draw = canvas.getContext('2d')!;
    draw.drawImage(image, 0, 0);
    const probe = document.createElement('i');
    probe.style.color = 'var(--muted)';
    document.body.append(probe);
    const muted = getComputedStyle(probe).color.match(/\d+/g)!.slice(0, 3).map(Number);
    probe.remove();
    return rects.map(rect => {
      const share = image.naturalWidth / 640;
      const [x, y] = [Math.ceil((rect.x + 4) * share), Math.ceil((rect.y + rect.height * 0.35) * share)];
      const { data } = draw.getImageData(x, y, Math.floor((rect.width - 8) * share), Math.floor(rect.height * 0.6 * share));
      let count = 0;
      for (let at = 0; at < data.length; at += 4) {
        if (muted.every((channel, i) => Math.abs(data[at + i] - channel) <= 24)) count += 1;
      }
      return count;
    });
  }, bodies);
}

test.describe('the export picture', () => {
  for (const palette of ['light', 'dark', 'contrast']) {
    for (const [id, workflow] of [
      ['two-nodes', TWO_NODES],
      ['synthetic_biology_design_simulation', readTemplate('synthetic_biology_design_simulation')],
    ] as const) {
      test(`names the ports and parameters of ${id} as the canvas does, in the ${palette} theme`, async ({ editorHost, page, context }) => {
        await context.addInitScript(name => localStorage.setItem('bionodulo.palette', name), palette);
        serve(editorHost, { [id]: workflow });
        await openTemplate(editorHost, page, id, workflow);
        const canvas = await canvasLabels(page);
        const steps = workflow.nodes.filter(node => node.type !== 'note');

        for (const size of VIEWPORTS) {
          await resizeTo(page, size);
          await openExport(page);
          const picture = await pictureNodes(page, workflow);
          expect(picture).toHaveLength(steps.length);
          picture.forEach((node, index) => {
            const title = steps[index].ui!.title!;
            for (const side of ['left', 'right'] as const) {
              expect(node[side], `${side} rows of ${title}`).toHaveLength(canvas[title][side].length);
              node[side].forEach((name, row) => {
                const whole = canvas[title][side][row];
                if (name.endsWith('…')) expect(whole.startsWith(name.slice(0, -1)), `"${name}" is a start of "${whole}"`).toBe(true);
                else expect(name).toBe(whole);
              });
            }
            expect(node.left.length + node.right.length, `${title} has rows`).toBeGreaterThan(0);
            expect(node.fontSize * 0.92, `text size of ${title}`).toBeGreaterThanOrEqual(9);
          });

          const image = await page.locator('.export-image').evaluate((img: HTMLImageElement) => {
            const box = img.getBoundingClientRect();
            return { width: img.naturalWidth, height: img.naturalHeight, ratio: box.width / box.height };
          });
          expect(image.width).toBe(Math.round(640 * 0.92));
          expect(image.height).toBe(Math.round(400 * 0.92));
          expect(Math.abs(image.ratio - 1.6)).toBeLessThanOrEqual(0.02);
          for (const [index, count] of (await mutedPixels(page, picture.map(node => node.body))).entries()) {
            expect(count, `row text drawn in ${steps[index].ui!.title}`).toBeGreaterThan(0);
          }
          await shoot(page, `export-${size.width}-${palette}-${id}`);
          await page.keyboard.press('Escape');
          await expect(page.locator('.modal-content')).toHaveCount(0);
        }
      });
    }
  }

  test('marks the rows of a middling workflow and leaves the nodes of a large one plain', async ({ editorHost, page }) => {
    const middling = readTemplate('protein_structure_database_workflow');
    const large = readTemplate('robust_designer');
    serve(editorHost, { middling, large });

    await openTemplate(editorHost, page, 'middling', middling);
    await openExport(page);
    const marked = await pictureNodes(page, middling);
    expect(marked.length).toBeGreaterThan(0);
    for (const node of marked) {
      expect([...node.left, ...node.right]).toEqual([]);
      expect(node.marks).toBeGreaterThan(0);
    }
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await shoot(page, `export-${size.width}-light-protein_structure_database_workflow`);
    }

    await openTemplate(editorHost, page, 'large', large);
    await openExport(page);
    expect(await pictureNodes(page, large)).toEqual([]);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await shoot(page, `export-${size.width}-light-robust_designer`);
    }
  });
});

test.describe('the cards', () => {
  const shipped = Object.fromEntries(readdirSync(TEMPLATES_DIR).filter(file => file.endsWith('.json')).sort()
    .map(file => [file.replace(/\.json$/, ''), readTemplate(file.replace(/\.json$/, ''))]));

  for (const palette of ['light', 'dark']) {
    test(`cards of the recent workflows and the templates draw plain nodes, in the ${palette} theme`, async ({ editorHost, page, context }) => {
      await context.addInitScript(name => localStorage.setItem('bionodulo.palette', name), palette);
      await page.setViewportSize(VIEWPORTS[0]);
      const opened = ['synthetic_biology_design_simulation', 'protein_structure_database_workflow', 'robust_designer'];
      serve(editorHost, shipped);
      for (const id of opened) await openTemplate(editorHost, page, id, shipped[id]);

      await page.locator('nav.left-rail').getByRole('button', { name: 'Help' }).click();
      await page.getByRole('menuitem', { name: /Welcome/ }).click();
      const thumbs = page.locator('img.welcome-recent-thumb');
      await expect(thumbs).toHaveCount(opened.length);
      for (const src of await thumbs.evaluateAll(images => images.map(image => (image as HTMLImageElement).src))) {
        const svg = decodeURIComponent(src);
        expect(svg).toContain('width="240" height="150"');
        expect(svg).not.toContain('node-rows');
      }
      await thumbs.last().scrollIntoViewIfNeeded();
      await page.waitForTimeout(400);
      await shoot(page, `cards-recents-1440-${palette}`);
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-content')).toHaveCount(0);

      // Without pictures of the host the browser draws the cards itself.
      await page.keyboard.press('Control+3');
      const cards = page.getByRole('dialog', { name: 'Templates' }).locator('.template-card');
      await expect(cards).toHaveCount(Object.keys(shipped).length);
      await expect(cards.locator('.template-thumbnail img')).toHaveCount(Object.keys(shipped).length);
      await page.waitForTimeout(400);
      await shoot(page, `cards-gallery-1440-${palette}`);
    });
  }

  test('cards of the templates show the pictures the host has', async ({ editorHost, page }) => {
    await page.setViewportSize(VIEWPORTS[0]);
    serve(editorHost, shipped, true);
    editorHost.beforeLoad(async () => {
      await page.route('**/api/workflow_templates/*/thumbnail.png', route => {
        const stem = new URL(route.request().url()).pathname.split('/').at(-2)!.replace(/\.json$/, '');
        return route.fulfill({ status: 200, contentType: 'image/png', body: readFileSync(new URL(`${stem}.png`, TEMPLATES_DIR)) });
      });
    });
    await editorHost.open('/');
    await page.keyboard.press('Control+3');
    const images = page.getByRole('dialog', { name: 'Templates' }).locator('.template-thumbnail img');
    await expect(images).toHaveCount(Object.keys(shipped).length);
    await expect(images.first()).toHaveAttribute('src', /thumbnail\.png$/);
    await page.waitForTimeout(400);
    await shoot(page, 'cards-gallery-host-1440-light');
  });
});

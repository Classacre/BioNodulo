import { mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { catalog, expect, test } from '../fixtures';
import { resizeTo, VIEWPORTS } from './look';
import { mutedPixels, openExport, openTemplate, pictureNodes, readTemplate, serve, TEMPLATES_DIR, type TemplateFile } from './pictures';

// The picture of a workflow: the export names each node's ports and parameters
// as the canvas does where they are large enough to read, and the recent and
// template cards, which are too small for that, keep their plain nodes.

const OUT = fileURLToPath(new URL('../../test-results/ux/CP-111/', import.meta.url));

/** Two linked nodes side by side, as a person's first workflow. */
const TWO_NODES: TemplateFile = {
  version: '2.0', app: 'bionodulo', name: 'Two nodes', description: '', groups: [],
  nodes: [
    { id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { title: 'FastQC' } },
    { id: 'report', type: 'multiqc', position: [300, 0], params: {}, ui: { title: 'MultiQC' } },
  ],
  edges: [{ id: 'e', from: { node: 'qc', output: 'report_dir' }, to: { node: 'report', input: 'reports' } }],
};

async function shoot(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: `${OUT}${name}.png` });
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
          expect(picture.nodes).toHaveLength(steps.length);
          picture.nodes.forEach((node, index) => {
            const title = steps[index].ui!.title!;
            for (const side of ['left', 'right'] as const) {
              expect(node[side], `${side} rows of ${title}`).toHaveLength(canvas[title][side].length);
              node[side].forEach((name, row) => {
                const whole = canvas[title][side][row];
                // Whole, or its start and, after the ellipsis, nothing or its end.
                const [start, end] = name.split('…');
                if (end === undefined) expect(name).toBe(whole);
                else expect(whole.startsWith(start) && whole.endsWith(end), `"${name}" is "${whole}" cut`).toBe(true);
              });
              expect(new Set(node[side]).size, `${side} rows of ${title} read differently`).toBe(new Set(canvas[title][side]).size);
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
          const src = (await page.locator('.export-image').getAttribute('src'))!;
          const drawn = await mutedPixels(page, src, picture.nodes.map(node => node.body), picture.width);
          for (const [index, count] of drawn.entries()) {
            expect(count, `row text drawn in ${steps[index].ui!.title}`).toBeGreaterThan(0);
          }
          await shoot(page, `export-${size.width}-${palette}-${id}`);
          await page.keyboard.press('Escape');
          await expect(page.locator('.modal-content')).toHaveCount(0);
        }
      });
    }
  }

  // Measured in the browser's own font, which decides how much of a name fits.
  test('draws no two cut names alike on one side of a node, in any shipped template', async ({ editorHost, page }) => {
    editorHost.api({ '/object_info': catalog });
    await editorHost.open('/');
    await page.evaluate(() => document.fonts.ready);
    for (const file of readdirSync(TEMPLATES_DIR).filter(name => name.endsWith('.json'))) {
      const { nodes } = await pictureNodes(page, readTemplate(file.replace(/\.json$/, '')));
      for (const node of nodes) {
        for (const names of [node.left, node.right]) {
          const cut = names.filter(name => name.includes('…'));
          expect(new Set(cut).size, `${file}: ${names.join(', ')}`).toBe(cut.length);
        }
      }
    }
  });

  test('marks the rows of a middling workflow and leaves the nodes of a large one plain', async ({ editorHost, page }) => {
    const middling = readTemplate('variant_calling_pipeline');
    const large = readTemplate('robust_designer');
    serve(editorHost, { middling, large });

    await openTemplate(editorHost, page, 'middling', middling);
    await openExport(page);
    const { nodes: marked } = await pictureNodes(page, middling);
    expect(marked.length).toBeGreaterThan(0);
    for (const node of marked) {
      expect([...node.left, ...node.right]).toEqual([]);
      expect(node.marks).toBeGreaterThan(0);
    }
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await shoot(page, `export-${size.width}-light-variant_calling_pipeline`);
    }

    await openTemplate(editorHost, page, 'large', large);
    await openExport(page);
    expect((await pictureNodes(page, large)).nodes).toEqual([]);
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

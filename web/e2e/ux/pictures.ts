import { readFileSync } from 'node:fs';
import type { Page } from '@playwright/test';
import { catalog, expect, type EditorHost } from '../fixtures';

// What the specs of the export picture share: opening a workflow and the
// export dialog, and reading what the picture is made of.

export const TEMPLATES_DIR = new URL('../../../templates/', import.meta.url);

export interface TemplateNode { id: string; type: string; position: [number, number]; params?: Record<string, unknown>; ui?: { title?: string } }
export interface TemplateFile { name: string; nodes: TemplateNode[]; edges: unknown[]; [key: string]: unknown }

export const readTemplate = (id: string) => JSON.parse(readFileSync(new URL(`${id}.json`, TEMPLATES_DIR), 'utf8')) as TemplateFile;

export function serve(editorHost: EditorHost, files: Record<string, TemplateFile>, withPictures = false) {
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

export async function openTemplate(editorHost: EditorHost, page: Page, id: string, workflow: TemplateFile) {
  await editorHost.open(`/?template=${id}`);
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  await page.evaluate(() => document.fonts.ready);
}

export async function openExport(page: Page) {
  await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });
  await page.keyboard.press('Control+e');
  await expect(page.getByRole('dialog', { name: 'Export workflow' })).toBeVisible();
  await expect(page.locator('.export-image')).toBeVisible();
  // The dialog scales in for 150 ms.
  await page.waitForTimeout(400);
}

export interface PictureNode { left: string[]; right: string[]; marks: number; fontSize: number; body: { x: number; y: number; width: number; height: number } }

/** What the picture the export shows is made of, and its size before Resolution: the same renderer, workflow, catalogue and colours. */
export async function pictureNodes(
  page: Page, workflow: TemplateFile, quality = 0.92,
): Promise<{ width: number; height: number; nodes: PictureNode[] }> {
  return page.evaluate(async ([source, share]) => {
    const load = (path: string) => import(/* @vite-ignore */ path);
    const { exportPicture, appThumbnailTheme } = await load('/src/utils/workflowPicture.ts');
    const { normalizeObjectInfo } = await load('/src/hooks/data/useObjectInfo.ts');
    const objectInfo = normalizeObjectInfo(await (await fetch('/api/object_info')).json());
    const picture = exportPicture(source, { objectInfo, theme: appThumbnailTheme(), quality: share });
    const svg = new DOMParser().parseFromString(decodeURIComponent(picture.svg.slice(picture.svg.indexOf(',') + 1)), 'image/svg+xml');
    const nodes = [...svg.querySelectorAll('.node-rows')].map(group => {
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
    return { width: picture.width, height: picture.height, nodes };
  }, [workflow, quality] as const);
}

/**
 * How many pixels of an image are in the muted colour inside each of these
 * bodies, below the header. `naturalWidth` is the width of the picture the
 * bodies were read from.
 */
export async function mutedPixels(
  page: Page, src: string, bodies: PictureNode['body'][], naturalWidth: number,
): Promise<number[]> {
  return page.evaluate(async ([source, rects, drawnWidth]) => {
    const image = new Image();
    image.src = source;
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
      const share = image.naturalWidth / drawnWidth;
      const [x, y] = [Math.ceil((rect.x + 4) * share), Math.ceil((rect.y + rect.height * 0.35) * share)];
      const { data } = draw.getImageData(x, y, Math.floor((rect.width - 8) * share), Math.floor(rect.height * 0.6 * share));
      let count = 0;
      for (let at = 0; at < data.length; at += 4) {
        if (muted.every((channel, i) => Math.abs(data[at + i] - channel) <= 24)) count += 1;
      }
      return count;
    });
  }, [src, bodies, naturalWidth] as const);
}

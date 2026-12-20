import type { Locator, Page } from '@playwright/test';
import { expect, test } from '../fixtures';

// A workflow file an older build saved keeps its frames in a list of groups
// beside the nodes. Opened today, each group is a frame on the canvas, named
// and coloured as it was, holding the nodes that lay in it, and moving with
// them.
const older = {
  version: '2.0', app: 'bionodulo', name: 'Older frames', description: '',
  nodes: [
    { id: 'reads', type: 'string_primitive', position: [40, 70], params: { value: 'reads.fastq' } },
    { id: 'show', type: 'debug', position: [340, 70], params: {} },
    { id: 'report', type: 'debug', position: [40, 520], params: {} },
  ],
  edges: [{ id: 'reads-show', from: { node: 'reads', output: 'value' }, to: { node: 'show', input: 'value' } }],
  groups: [
    { id: 'qc', name: 'Quality control', position: [0, 0], width: 640, height: 340, color: '#22c55e', collapsed: false },
    { id: 'summary', name: 'Summary', position: [0, 450], width: 360, height: 260, color: '#f59e0b', collapsed: true },
  ],
  outputs: {}, parameters: [],
};

const frame = (page: Page, id: string) => page.locator(`.react-flow__node-group[data-id="${id}"]`);
const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);

async function boxOf(locator: Locator) {
  const box = await locator.boundingBox();
  expect(box, `${locator} has no box`).not.toBeNull();
  return box!;
}

async function expectInside(inner: Locator, outer: Locator) {
  const a = await boxOf(inner);
  const b = await boxOf(outer);
  expect(a.x).toBeGreaterThanOrEqual(b.x - 1);
  expect(a.y).toBeGreaterThanOrEqual(b.y - 1);
  expect(a.x + a.width).toBeLessThanOrEqual(b.x + b.width + 1);
  expect(a.y + a.height).toBeLessThanOrEqual(b.y + b.height + 1);
}

test('a workflow file of an older build opens with its groups as frames that hold and carry their nodes', async ({ editorHost, page }) => {
  await editorHost.open();
  await page.keyboard.press('Control+i');
  const dialog = page.getByRole('dialog', { name: 'Import workflow' });
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'older-frames.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(older)),
  });
  await dialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.locator('.wf-tab.active')).toContainText('Older frames');

  // Two frames, titled as the groups were named, each around its nodes.
  await expect(page.locator('.react-flow__node-group')).toHaveCount(2);
  await expect(frame(page, 'qc').locator('.bio-group-node-label')).toHaveText('Quality control');
  await expect(frame(page, 'summary').locator('.bio-group-node-label')).toHaveText('Summary');
  const colourOf = (id: string) => frame(page, id).locator('.bio-group-node')
    .evaluate(el => (el as HTMLElement).style.getPropertyValue('--bio-group-color'));
  expect(await colourOf('qc')).toBe('#22c55e');
  expect(await colourOf('summary')).toBe('#f59e0b');
  for (const id of ['reads', 'show']) await expectInside(node(page, id), frame(page, 'qc'));
  await expectInside(node(page, 'report'), frame(page, 'summary'));
  // The collapsed group opens as an open frame: its node is on show.
  await expect(node(page, 'report')).toBeVisible();

  // Moving a frame carries the nodes in it; the other frame's node stays.
  const label = await boxOf(frame(page, 'qc').locator('.bio-group-node-label'));
  const before = { frame: await boxOf(frame(page, 'qc')), reads: await boxOf(node(page, 'reads')), report: await boxOf(node(page, 'report')) };
  const from = { x: label.x + label.width + 40, y: label.y + label.height / 2 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 8, from.y + 4, { steps: 2 });
  await page.mouse.move(from.x + 160, from.y + 90, { steps: 10 });
  await page.mouse.up();

  const after = { frame: await boxOf(frame(page, 'qc')), reads: await boxOf(node(page, 'reads')), report: await boxOf(node(page, 'report')) };
  const moved = { x: after.frame.x - before.frame.x, y: after.frame.y - before.frame.y };
  expect(Math.abs(moved.x)).toBeGreaterThan(50);
  expect(after.reads.x - before.reads.x).toBeCloseTo(moved.x, 0);
  expect(after.reads.y - before.reads.y).toBeCloseTo(moved.y, 0);
  expect(after.report).toEqual(before.report);
  for (const id of ['reads', 'show']) await expectInside(node(page, id), frame(page, 'qc'));
});

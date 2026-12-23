import type { Page, TestInfo } from '@playwright/test';
import { catalog, expect, test } from '../fixtures';
import { expectInside, resizeTo, settled, VIEWPORTS } from './look';

// The first node search of a session, while its code is still on its way: the
// command palette and Quick Add keep what is typed and act on it once.

const PART = '**/src/features/nodeSearch/nodeSearches.ts*';
const FUSE = /\/fuse[^/]*\.m?js/;

const nodesOf = (page: Page, type: string) => page.locator(`.react-flow__node[data-id^="${type}_"]`);
const nodes = (page: Page) => page.locator('.react-flow__node');
const quickAdd = (page: Page) => page.locator('.quick-add');
const host = (page: Page) => page.locator('.workflow-canvas-host');

/** Holds back a file until the returned function is called. */
async function hold(page: Page, file: string | RegExp): Promise<() => void> {
  let release = () => {};
  const arrived = new Promise<void>(resolve => { release = resolve; });
  await page.route(file, async route => {
    await arrived;
    await route.continue();
  });
  return release;
}

async function spot(page: Page) {
  const box = (await page.locator('.react-flow__pane').boundingBox())!;
  return { x: Math.round(box.x + box.width * 0.4), y: Math.round(box.y + box.height * 0.3) };
}

const shoot = (page: Page, info: TestInfo, name: string) => page.screenshot({ path: info.outputPath(`${name}.png`) });

test('text and Enter typed at once after Ctrl+K add one node when the search arrives', async ({ editorHost, page }) => {
  const release = await hold(page, PART);
  await editorHost.open();
  await page.keyboard.press('Control+k');
  await page.keyboard.type('fast');
  await expect(page.locator('.bn-ui-command-input')).toHaveValue('fast');
  await page.keyboard.type('qc');
  await page.keyboard.press('Enter');
  await expect(page.locator('.bn-ui-command-list')).toHaveCount(0);
  await expect(nodes(page)).toHaveCount(0);
  release();
  await expect(nodesOf(page, 'fastqc')).toHaveCount(1);
  await expect(page.locator('.modal-overlay')).toHaveCount(0);
  await page.waitForTimeout(300);
  await expect(nodes(page)).toHaveCount(1);
});

test('text typed before and after the search arrives joins up', async ({ editorHost, page }) => {
  const release = await hold(page, PART);
  await editorHost.open();
  await page.keyboard.press('Control+k');
  await page.keyboard.type('trimmo');
  release();
  await page.keyboard.type('matic', { delay: 40 });
  await expect(page.locator('.bn-ui-command-list')).toBeVisible();
  await expect(page.locator('.bn-ui-command-input')).toHaveValue('trimmomatic');
  await expect(page.locator('.bn-ui-command-input')).toBeFocused();
});

test('a typo and Enter after a double click wait for the typo matcher too, and add one node at the point', async ({ editorHost, page }) => {
  const releaseFuse = await hold(page, FUSE);
  const release = await hold(page, PART);
  await editorHost.open();
  const point = await spot(page);
  await page.mouse.dblclick(point.x, point.y);
  await page.keyboard.type('trimomatic');
  await page.keyboard.press('Enter');
  release();
  await expect(quickAdd(page).locator('.quick-add-footer')).toBeVisible();
  await expect(quickAdd(page).locator('.quick-add-input')).toHaveValue('trimomatic');
  await expect(nodes(page)).toHaveCount(0);
  releaseFuse();
  const added = nodesOf(page, 'trimmomatic');
  await expect(added).toHaveCount(1);
  await expect(quickAdd(page)).toHaveCount(0);
  const box = (await added.boundingBox())!;
  expect(Math.abs(box.x - point.x)).toBeLessThanOrEqual(2);
  expect(Math.abs(box.y - point.y)).toBeLessThanOrEqual(2);
  await page.waitForTimeout(300);
  await expect(nodes(page)).toHaveCount(1);
});

for (const [name, frame, option, title] of [
  ['the palette', '.bn-ui-command', '.bn-ui-command-item', '.bn-ui-command-label'],
  ['Quick Add', '.quick-add', '.quick-add-option', '.quick-add-option-title'],
]) {
  test(`Down and then Enter choose the second row of ${name}`, async ({ editorHost, page }) => {
    await editorHost.open();
    const point = await spot(page);
    const open = () => (frame === '.quick-add' ? page.mouse.dblclick(point.x, point.y) : page.keyboard.press('Control+k'));
    // What the second row is, from a search that is there.
    await open();
    await page.keyboard.type('samtools');
    const rows = page.locator(`${frame} ${option}`);
    await expect(rows.first()).toContainText(/samtools/i);
    const second = rows.nth(1).locator(title);
    const expected = (await second.innerText()).replace(/^Add /, '');
    await page.keyboard.press('Escape');

    const release = await hold(page, PART);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#bn-boot').waitFor({ state: 'detached' });
    await open();
    await page.keyboard.type('samtools');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await expect(nodes(page)).toHaveCount(0);
    release();
    await expect(nodes(page)).toHaveCount(1);
    const type = (await nodes(page).getAttribute('data-id'))!.replace(/_[0-9a-f]{8}$/, '');
    expect(catalog[type].display_name).toBe(expected);
  });
}

test('a link let go of while the search is on its way is wired to the node', async ({ editorHost, page }) => {
  const graph = {
    version: '2.0', app: 'bionodulo', name: 'First search', description: '', groups: [], edges: [],
    nodes: [{ id: 'reads', type: 'input_fastq', position: [0, 0], params: {} }],
  };
  editorHost.api({
    '/workflow_templates': { templates: [{ id: 'first', name: 'First search', filename: 'first.json', description: '', category: 'Testing', tags: [], tools: [], node_count: 1 }] },
    '/workflow_templates/first.json': graph,
  });
  const release = await hold(page, PART);
  await editorHost.open('/?template=first');
  await expect(nodes(page)).toHaveCount(1);
  await settled(page);
  const port = (await page.locator('.react-flow__handle.source[data-handleid="read1"]').boundingBox())!;
  const from = { x: port.x + port.width / 2, y: port.y + port.height / 2 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 12, from.y + 4, { steps: 3 });
  await page.mouse.move(from.x + 180, from.y + 120, { steps: 12 });
  await page.mouse.up();
  await expect(quickAdd(page)).toHaveCount(1);
  await page.keyboard.type('fastqc');
  await page.keyboard.press('Enter');
  await expect(page.locator('.quick-add-pending-link path')).toBeVisible();
  release();
  await expect(nodesOf(page, 'fastqc')).toHaveCount(1);
  await expect(page.locator('.react-flow__edge')).toHaveCount(1);
});

test('keys while the palette is on its way do not reach the workflow, and Escape gives the focus back', async ({ editorHost, page }) => {
  await editorHost.open();
  const point = await spot(page);
  await page.mouse.dblclick(point.x, point.y);
  await page.keyboard.type('string');
  await expect(quickAdd(page).locator('.quick-add-option').first()).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(nodes(page)).toHaveCount(1);
  // A second start keeps the open workflow; only then is the part held back.
  await page.waitForTimeout(600);
  await hold(page, PART);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  const node = nodes(page);
  await expect(node).toHaveCount(1);
  await node.locator('.bio-node-header').click();
  await expect(node).toBeFocused();

  await page.keyboard.press('Control+k');
  await page.keyboard.press('Delete');
  await page.keyboard.press('Control+z');
  await page.keyboard.press('Escape');
  await expect(page.locator('.modal-overlay')).toHaveCount(0);
  await expect(node).toHaveCount(1);
  await expect(node).toBeFocused();
});

test('a waiting search is not drawn for one frame in its first 0.3 seconds', async ({ editorHost, page }) => {
  await hold(page, PART);
  await editorHost.open();
  const point = await spot(page);
  const drawn = (selector: string) => page.evaluate(wanted => new Promise<{ frames: number; highest: number }>(resolve => {
    let first = 0;
    let frames = 0;
    let highest = 0;
    const look = () => {
      const box = document.querySelector(wanted);
      if (box) {
        first ||= performance.now();
        frames += 1;
        highest = Math.max(highest, Number(getComputedStyle(box).opacity));
      }
      if (first && performance.now() - first > 300) resolve({ frames, highest });
      else requestAnimationFrame(look);
    };
    look();
  }), selector);

  for (const [selector, open] of [
    ['.quick-add', () => page.mouse.dblclick(point.x, point.y)],
    ['.modal-overlay', () => page.keyboard.press('Control+k')],
  ] as const) {
    const seen = drawn(selector);
    await open();
    const { frames, highest } = await seen;
    expect(frames, selector).toBeGreaterThan(5);
    expect(highest, selector).toBe(0);
    await expect(page.locator(selector)).toHaveCSS('opacity', '1');
    await page.keyboard.press('Escape');
    await expect(page.locator(selector)).toHaveCount(0);
  }
});

test('the waiting Quick Add stands beside the pointer, inside the canvas', async ({ editorHost, page }) => {
  await hold(page, PART);
  await editorHost.open();
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    const box = (await host(page).boundingBox())!;
    for (const point of [
      { x: box.x + box.width - 20, y: box.y + box.height * 0.3 },
      { x: box.x + box.width * 0.5, y: box.y + box.height - 20 },
    ]) {
      await page.mouse.dblclick(point.x, point.y);
      await expect(quickAdd(page)).toHaveCSS('opacity', '1');
      await expectInside(quickAdd(page), host(page));
      const search = (await quickAdd(page).boundingBox())!;
      const gap = Math.max(search.y - point.y, point.y - (search.y + search.height));
      expect(gap, `${point.x},${point.y} against ${JSON.stringify(search)}`).toBeLessThanOrEqual(12);
      await page.keyboard.press('Escape');
      await expect(quickAdd(page)).toHaveCount(0);
    }
  }
});

test('a search that cannot be loaded says so with Reload, and only when it is asked for', async ({ editorHost, page }, info) => {
  let refused = 0;
  await page.route(PART, route => { refused += 1; return route.abort(); });
  await editorHost.open();
  await expect.poll(() => refused).toBeGreaterThan(0);
  await page.waitForTimeout(300);
  const message = page.getByText('This part of the editor could not be loaded');
  await expect(message).toHaveCount(0);

  const point = await spot(page);
  await page.mouse.dblclick(point.x, point.y);
  await expect(message.first()).toBeVisible();
  await expect(quickAdd(page)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Reload' }).first()).toBeVisible();
  await shoot(page, info, 'refused');
  await page.keyboard.press('Control+k');
  await expect(page.locator('.modal-overlay')).toHaveCount(0);
  // The rest of the editor works.
  await page.keyboard.press('Control+,');
  await expect(page.getByRole('dialog', { name: 'Settings' })).toBeVisible();
});

for (const language of ['en', 'es']) {
  for (const palette of ['light', 'dark']) {
    test(`the waiting searches look like the searches (${language}, ${palette})`, async ({ editorHost, page, context }, info) => {
      await context.addInitScript(([lang, id]) => {
        localStorage.setItem('bionodulo.language', lang);
        localStorage.setItem('bionodulo.palette', id);
      }, [language, palette]);
      const release = await hold(page, PART);
      await editorHost.open();
      const point = await spot(page);
      const look = async (when: string) => {
        await page.keyboard.press('Control+k');
        await page.keyboard.type('fast');
        await expect(page.locator('.modal-overlay')).toHaveCSS('opacity', '1');
        await page.waitForTimeout(200);
        const inPalette = (await page.locator('.bn-ui-command-input').boundingBox())!;
        await shoot(page, info, `palette-${when}-${language}-${palette}`);
        await page.keyboard.press('Escape');
        await page.mouse.dblclick(point.x, point.y);
        await expect(quickAdd(page)).toHaveCSS('opacity', '1');
        await page.waitForTimeout(200);
        await shoot(page, info, `quick-add-${when}-empty-${language}-${palette}`);
        await page.keyboard.type('fast');
        const inQuickAdd = (await page.locator('.quick-add-input').boundingBox())!;
        await shoot(page, info, `quick-add-${when}-${language}-${palette}`);
        for (const text of await page.locator('body').allInnerTexts()) expect(text).not.toMatch(/\b(commandPalette|quickAdd|nodePalette)\.\w/);
        await page.keyboard.press('Escape');
        return { inPalette, inQuickAdd };
      };
      const waiting = await look('waiting');
      release();
      await page.keyboard.press('Control+k');
      await expect(page.locator('.bn-ui-command-list')).toBeVisible();
      await page.keyboard.press('Escape');
      const there = await look('there');
      // The text does not move when the search takes the place of its waiting box.
      expect(waiting.inPalette.x).toBeCloseTo(there.inPalette.x, 0);
      expect(waiting.inPalette.y).toBeCloseTo(there.inPalette.y, 0);
      expect(waiting.inQuickAdd.x).toBeCloseTo(there.inQuickAdd.x, 0);
      expect(waiting.inQuickAdd.y).toBeCloseTo(there.inQuickAdd.y, 0);
    });
  }
}

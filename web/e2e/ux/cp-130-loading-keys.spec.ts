import type { Locator, Page, TestInfo } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';

// Keys and clicks while a dialog's code is on its way, the key of the
// Inspector in its own search box, and the marks a person looks for: the ring
// of a slider, the edge of a dialog, a message inside the palette.

const slider = {
  ...catalog.string_primitive, display_name: 'Slider Probe',
  input: { required: { amount: ['INT', { default: 4, min: 1, max: 10, display: 'slider' }] } },
};
const smallCatalog = { input_file: catalog.input_file, string_primitive: catalog.string_primitive, slider_probe: slider };

async function openNode(editorHost: EditorHost, page: Page, type: keyof typeof smallCatalog): Promise<Locator> {
  const graph = {
    version: '2.0', app: 'bionodulo', name: 'Keys', description: '', groups: [], edges: [],
    nodes: [{ id: 'only', type, position: [0, 0], params: {} }],
  };
  editorHost.api({
    '/object_info': smallCatalog,
    '/workspace/files': { path: '.', entries: [{ name: 'reads.fastq', path: 'reads.fastq', type: 'file', size: 4 }] },
    '/workflow_templates': { templates: [{ id: 'keys', name: 'Keys', filename: 'keys.json', description: '', category: 'Testing', tags: [], tools: [], node_count: 1 }] },
    '/workflow_templates/keys.json': graph,
  });
  await editorHost.open('/?template=keys');
  const node = page.locator('.react-flow__node');
  await expect(node).toHaveCount(1);
  return node;
}

async function select(node: Locator) {
  await node.locator('.bio-node-header').click();
  await expect(node).toHaveClass(/selected/);
}

/** A spot of the canvas that shows nothing. */
async function emptySpot(page: Page) {
  const box = (await page.locator('.react-flow__pane').boundingBox())!;
  return { x: box.x + 40, y: box.y + 40 };
}

/** Holds back a source file of the dev server until the returned function is called. */
async function hold(page: Page, file: string): Promise<() => void> {
  let release = () => {};
  const arrived = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/${file}*`, async route => {
    await arrived;
    await route.continue();
  });
  return release;
}

/** Presses Tab until a slider has the keyboard. */
async function tabToSlider(page: Page): Promise<Locator> {
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press('Tab');
    if (await page.evaluate(() => (document.activeElement as HTMLInputElement | null)?.type === 'range')) return page.locator(':focus');
  }
  throw new Error('Tab reaches no slider');
}

async function expectRing(control: Locator) {
  const ring = await control.evaluate(el => {
    const style = getComputedStyle(el);
    const probe = document.createElement('i');
    probe.style.color = 'var(--accent)';
    document.body.append(probe);
    const accent = getComputedStyle(probe).color;
    probe.remove();
    return { style: style.outlineStyle, width: style.outlineWidth, offset: style.outlineOffset, isAccent: style.outlineColor === accent };
  });
  expect(ring).toEqual({ style: 'solid', width: '2px', offset: '6px', isAccent: true });
}

const shoot = (page: Page, info: TestInfo, name: string) => page.screenshot({ path: info.outputPath(`${name}.png`) });

test('a dialog on its way keeps keys and clicks from the workflow, and Escape cancels it', async ({ editorHost, page }, info) => {
  await hold(page, 'src/components/panels/SettingsPanel.tsx');
  const node = await openNode(editorHost, page, 'string_primitive');
  const spot = await emptySpot(page);
  await select(node);

  await page.keyboard.press('Control+,');
  await page.mouse.click(spot.x, spot.y);
  await page.keyboard.press('Delete');
  await page.keyboard.press('Control+z');
  await expect(node).toHaveCount(1);
  await expect(node).toHaveClass(/selected/);

  await expect(page.getByRole('dialog', { name: /^Loading Settings/ })).toBeVisible();
  await page.waitForTimeout(300);
  await shoot(page, info, 'loading-settings');
  await page.keyboard.press('Escape');
  await expect(page.locator('.modal-content, .modal-pending')).toHaveCount(0);
  await expect(node).toHaveClass(/selected/);
  await page.keyboard.press('Delete');
  await expect(node).toHaveCount(0);
});

test('Escape right after Browse cancels a picker that is still on its way', async ({ editorHost, page }) => {
  const release = await hold(page, 'src/components/canvas/WorkspaceFilePicker.tsx');
  await openNode(editorHost, page, 'input_file');
  const browse = page.getByRole('button', { name: /^Browse for/ });
  await browse.click();
  await page.keyboard.press('Escape');
  release();
  await page.waitForTimeout(900);
  await expect(page.locator('.modal-content, .modal-pending')).toHaveCount(0);
  await expect(browse).toBeFocused();

  await browse.click();
  await expect(page.locator('.file-picker-filter')).toBeVisible();
});

for (const palette of ['light', 'dark']) {
  test(`a slider that has the keyboard shows the accent ring (${palette})`, async ({ editorHost, page, context }, info) => {
    await context.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette);
    const node = await openNode(editorHost, page, 'slider_probe');
    await select(node);
    await expectRing(await tabToSlider(page));
    await shoot(page, info, `slider-node-${palette}`);

    await page.keyboard.press('Escape');
    await page.mouse.click(...Object.values(await emptySpot(page)) as [number, number]);
    await page.keyboard.press('Control+e');
    await expect(page.getByRole('dialog', { name: 'Export workflow' })).toBeVisible();
    await expectRing(await tabToSlider(page));
    await page.waitForTimeout(300);
    await shoot(page, info, `slider-export-${palette}`);
  });
}

test('a theme saved as light with dark colours gives dialogs an edge, and a faint accent is said', async ({ editorHost, page }, info) => {
  await openNode(editorHost, page, 'string_primitive');
  await page.keyboard.press('Control+,');
  await page.locator('.settings-section-tabs').getByText('Appearance').first().click();
  const maker = page.locator('.palette-maker');
  await maker.scrollIntoViewIfNeeded();
  await expect(page.locator('.modal-content')).toHaveCSS('border-top-width', '0px');
  await shoot(page, info, 'maker-quiet');

  await maker.getByLabel('Theme name').fill('Dark as light');
  await maker.getByLabel('Base mode').selectOption('light');
  for (const [label, colour] of [['Surface', '#1a1a1a'], ['Canvas', '#111111'], ['Text', '#eeeeee'], ['Border', '#3a3a3a']]) {
    await maker.getByLabel(label, { exact: true }).fill(colour);
  }
  await expect(maker.getByRole('status')).toBeEmpty();
  await maker.getByLabel('Accent', { exact: true }).fill('#1d4ed8');
  await expect(maker.getByRole('status')).toContainText('hard to see on this surface colour');
  await maker.getByRole('status').scrollIntoViewIfNeeded();
  await shoot(page, info, 'maker-warning');
  await maker.getByRole('button', { name: 'Save theme' }).click();
  await page.keyboard.press('Escape');
  await expect(page.locator('.modal-content')).toHaveCount(0);

  await page.keyboard.press('Control+e');
  const dialog = page.getByRole('dialog', { name: 'Export workflow' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveCSS('border', '1px solid rgb(58, 58, 58)');
  expect(await page.evaluate(() => document.documentElement.classList.contains('dark'))).toBe(false);
  await page.waitForTimeout(300);
  await shoot(page, info, 'edge-dark-as-light');
});

test('F4 closes the Inspector from its search box and gives the focus back to the node', async ({ editorHost, page }) => {
  const node = await openNode(editorHost, page, 'string_primitive');
  await select(node);
  for (let round = 0; round < 2; round++) {
    await page.keyboard.press('F4');
    const inspector = page.getByRole('complementary', { name: 'Inspector' });
    await expect(inspector.locator('[data-inspector-focus]')).toBeFocused();
    await page.keyboard.press('F4');
    await expect(inspector).toHaveCount(0);
    await expect(node).toBeFocused();
  }
});

test('the palette says itself that its typo search did not load', async ({ editorHost, page }, info) => {
  await page.route(/fuse[^/]*\.m?js/, route => route.abort());
  await openNode(editorHost, page, 'string_primitive');
  await page.keyboard.press('Control+k');
  const input = page.locator('.bn-ui-command-input');
  await input.fill('string');
  const notice = page.locator('.bn-ui-command').getByRole('alert');
  await expect(notice).toBeVisible();
  await page.waitForTimeout(300);
  await shoot(page, info, 'palette-notice');
  await input.fill('');
  await expect(notice).toHaveCount(0);

  await input.fill('string');
  const loaded = page.waitForEvent('domcontentloaded');
  await notice.getByRole('button', { name: 'Reload' }).press('Enter');
  await loaded;
});

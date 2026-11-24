import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test, type ApiRoutes, type EditorHost } from '../fixtures';

// The keyboard is in a field of a node only while the user is editing that
// field and can see it. Each test walks one way the keyboard could be left in
// a field: it records where the focus is and every parameter, shown and
// stored, before and after, presses a one-key shortcut and a digit as someone
// working on the canvas would, and checks that no parameter changed that the
// user did not edit. Shift+1 (Fit) is sent as Playwright sends it, with the
// text "1"; a real keyboard types "!" there. The checks along a path are
// soft, so a path that fails still runs to its end and records (as the
// annotation "focus path") what its keys did.

const TYPES = ['macs2_callpeak', 'aldex2', 'string_operations', 'integer_primitive', 'debug'];
const smallCatalog = Object.fromEntries(TYPES.map(id => [id, catalog[id]]));

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown> }
const NAME = 'Field focus';
const workflow = {
  name: NAME,
  groups: [],
  nodes: [
    { id: 'peaks', type: 'macs2_callpeak', position: [0, 0], params: {} },
    { id: 'counts', type: 'aldex2', position: [320, 0], params: {} },
    { id: 'ops', type: 'string_operations', position: [640, 0], params: { operation: 'upper', string: 'hello' } },
    { id: 'num', type: 'integer_primitive', position: [0, 520], params: { value: 3 } },
    { id: 'show', type: 'debug', position: [320, 520], params: {} },
  ] as TemplateNode[],
  edges: [],
};

const routes: ApiRoutes = {
  '/object_info': smallCatalog,
  '/workflow_templates': {
    templates: [{ id: 'focus', name: NAME, filename: 'focus.json', description: '', category: 'Testing', tags: [], tools: [], node_count: 5 }],
  },
  '/workflow_templates/focus.json': workflow,
};

type Ids = Record<string, string>;

/** Opens the workflow through its template link; its nodes get fresh ids ending in their index, mapped back here. */
async function open(editorHost: EditorHost, page: Page): Promise<Ids> {
  editorHost.api(routes);
  await editorHost.open('/?template=focus');
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  return Object.fromEntries(workflow.nodes.map((node, index) => [
    node.id, loaded.find(id => id.startsWith(`${node.type}_`) && id.endsWith(`_${index}`)) ?? node.id,
  ]));
}

const nodeOf = (page: Page, ids: Ids, name: string) => page.locator(`.react-flow__node[data-id="${ids[name]}"]`);
const fieldOf = (page: Page, ids: Ids, name: string, key: string) =>
  nodeOf(page, ids, name).locator(`[data-widget="${key}"] :is(input, select, textarea)`).first();

/** Waits until the camera has stopped moving (a fit is animated), so positions read next are final. */
async function cameraAtRest(page: Page) {
  const camera = () => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
  await expect.poll(async () => {
    const before = await camera();
    await page.waitForTimeout(120);
    return before === await camera();
  }).toBe(true);
}

/** Selects a node by its header and frames it (Fit selection, 100 % when it fits). */
async function frame(page: Page, ids: Ids, name: string) {
  const header = (await nodeOf(page, ids, name).locator('.bio-node-header').boundingBox())!;
  await page.mouse.click(header.x + header.width - 10, header.y + header.height / 2);
  await page.keyboard.press('Shift+2');
  await page.waitForTimeout(400);
  await cameraAtRest(page);
}

/** A point of the canvas where nothing but the canvas is. */
async function emptyPoint(page: Page, avoid?: { x: number; y: number }): Promise<{ x: number; y: number }> {
  const point = await page.evaluate(far => {
    const pane = document.querySelector('.react-flow__pane')!.getBoundingClientRect();
    const spots: { x: number; y: number }[] = [];
    for (let fy = 0.08; fy < 0.95; fy += 0.04) {
      for (let fx = 0.04; fx < 0.96; fx += 0.04) {
        const x = Math.round(pane.left + pane.width * fx);
        const y = Math.round(pane.top + pane.height * fy);
        if (document.elementFromPoint(x, y)?.classList.contains('react-flow__pane')) spots.push({ x, y });
      }
    }
    if (!far) return spots[0] ?? null;
    // The spot farthest from `far`.
    return spots.sort((a, b) => Math.hypot(b.x - far.x, b.y - far.y) - Math.hypot(a.x - far.x, a.y - far.y))[0] ?? null;
  }, avoid ?? null);
  expect(point, 'an empty spot on the canvas').not.toBeNull();
  return point!;
}

/** Pans the view by (dx, dy) screen pixels with the middle button, from an empty spot. */
async function pan(page: Page, dx: number, dy: number) {
  const from = await emptyPoint(page);
  await page.mouse.move(from.x, from.y);
  await page.mouse.down({ button: 'middle' });
  await page.mouse.move(from.x + dx / 2, from.y + dy / 2, { steps: 4 });
  await page.mouse.move(from.x + dx, from.y + dy, { steps: 4 });
  await page.mouse.up({ button: 'middle' });
  await cameraAtRest(page);
}

interface Seen {
  /** Where the keyboard is: body, a node, a field of a node, or another control. */
  active: string;
  /** Whether the focused field lies wholly inside the canvas. */
  activeInSight: boolean | null;
  /** Every parameter field as shown, by "<node>.<key>". */
  shown: Record<string, string>;
  /** Every stored parameter of the workflow, by "<node>.<key>". */
  stored: Record<string, string>;
}

async function seen(page: Page, ids: Ids): Promise<Seen> {
  // Local tabs are written to the browser half a second after an edit.
  await page.waitForTimeout(700);
  return page.evaluate(({ ids, name }) => {
    const short = Object.fromEntries(Object.entries(ids).map(([key, id]) => [id, key]));
    const active = document.activeElement as HTMLElement | null;
    const node = active?.closest('.react-flow__node');
    const row = active?.closest('[data-widget]');
    const label = !active || active === document.body ? 'body'
      : node && row ? `field ${short[node.getAttribute('data-id') ?? '']}.${row.getAttribute('data-widget')}`
      : node && active === node ? `node ${short[node.getAttribute('data-id') ?? '']}`
      : `${active.tagName.toLowerCase()}${active.getAttribute('aria-label') ? ` "${active.getAttribute('aria-label')}"` : ''}`;
    let activeInSight: boolean | null = null;
    if (node && row) {
      const pane = document.querySelector('.react-flow__pane')!.getBoundingClientRect();
      const box = active!.getBoundingClientRect();
      activeInSight = box.width > 0 && box.left >= pane.left - 0.5 && box.top >= pane.top - 0.5
        && box.right <= pane.right + 0.5 && box.bottom <= pane.bottom + 0.5
        && getComputedStyle(active!).visibility === 'visible';
    }
    const shown: Record<string, string> = {};
    for (const el of document.querySelectorAll<HTMLElement>('.react-flow__node[data-id]')) {
      const who = short[el.getAttribute('data-id') ?? ''];
      for (const w of el.querySelectorAll<HTMLElement>('[data-widget]')) {
        const control = w.querySelector<HTMLInputElement>('input, select, textarea');
        if (!control) continue;
        shown[`${who}.${w.getAttribute('data-widget')}`] = control.type === 'checkbox' ? String(control.checked) : control.value;
      }
    }
    const stored: Record<string, string> = {};
    const record = JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as {
      workflows?: { name: string; nodes: { id: string; params?: Record<string, unknown> }[] }[];
    };
    for (const n of record.workflows?.find(w => w.name === name)?.nodes ?? []) {
      for (const [key, value] of Object.entries(n.params ?? {})) stored[`${short[n.id] ?? n.id}.${key}`] = JSON.stringify(value);
    }
    return { active: label, activeInSight, shown, stored };
  }, { ids, name: NAME });
}

/** What differs between two looks at the workflow, shown or stored. */
function changes(before: Seen, after: Seen): string[] {
  const out: string[] = [];
  for (const [where, a, b] of [['shown', before.shown, after.shown], ['stored', before.stored, after.stored]] as const) {
    for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
      // A field that is drawn only before or only after (a row opened or closed) is not a change of its value.
      if (where === 'shown' && (!(key in a) || !(key in b))) continue;
      if (a[key] !== b[key]) out.push(`${where} ${key}: ${a[key] ?? '(none)'} -> ${b[key] ?? '(none)'}`);
    }
  }
  return out.sort();
}

/** A one-key shortcut and a digit, as someone working on the canvas presses them. */
async function pressCanvasKeys(page: Page) {
  await page.keyboard.press('7');
  await page.keyboard.press('Shift+1');
  await page.waitForTimeout(300);
}

/** A press on an empty part of the canvas: whatever the keys typed is stored now if it was typed into a field. */
async function finish(page: Page) {
  const at = await emptyPoint(page);
  await page.mouse.click(at.x, at.y);
}

/** Records the path for the report and checks that only `edited` changed, as expected. */
function judge(path: string, before: Seen, middle: Seen, after: Seen, edited: string[]) {
  const changed = changes(before, after);
  const unedited = changed.filter(line => !edited.some(key => line.includes(` ${key}:`)));
  test.info().annotations.push({
    type: 'focus path',
    description: `${path} | keyboard after the gesture: ${middle.active}${middle.activeInSight === false ? ' (out of sight)' : ''}`
      + ` | changed: ${changed.length ? changed.join('; ') : 'nothing'}`,
  });
  expect.soft(unedited, `${path}: a parameter the user did not edit changed`).toEqual([]);
}

/** The keyboard is not in a field of a node. */
function expectCanvasKeyboard(state: Seen) {
  expect.soft(state.active, 'the keyboard is still in a field').not.toMatch(/^field /);
}

/** Whether the element lies wholly inside the canvas. */
async function wholeInSight(page: Page, element: Locator): Promise<boolean> {
  const pane = (await page.locator('.react-flow__pane').boundingBox())!;
  const box = (await element.boundingBox())!;
  return box.x >= pane.x - 0.5 && box.y >= pane.y - 0.5
    && box.x + box.width <= pane.x + pane.width + 0.5 && box.y + box.height <= pane.y + pane.height + 0.5;
}

/** The zoom the canvas is drawn at. */
async function zoomOf(page: Page): Promise<number> {
  const transform = await page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
  return Number(/scale\(([^)]+)\)/.exec(transform)?.[1] ?? NaN);
}

/**
 * After a press on a field out of sight (owner decision D-96): the node is
 * selected, the keyboard stays on the canvas, and the view has moved, at the
 * same zoom, so the whole field shows and a second press can edit it.
 */
async function expectBroughtIntoSight(page: Page, node: Locator, field: Locator, zoom: number, state: Seen) {
  await expect.soft(node).toHaveClass(/selected/);
  expectCanvasKeyboard(state);
  await cameraAtRest(page);
  expect.soft(await wholeInSight(page, field), 'the press brought the whole field into sight').toBe(true);
  expect.soft(await zoomOf(page), 'the press kept the zoom').toBeCloseTo(zoom, 5);
}

test.describe('the keyboard leaves a field', () => {
  test('1. Enter commits and gives the keyboard to the node; a shortcut and a digit change nothing; one undo step', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    const name = fieldOf(page, ids, 'peaks', 'name');
    await name.click();
    await page.keyboard.press('Control+a');
    await page.keyboard.type('peaks_a');
    await page.keyboard.press('Enter');
    const middle = await seen(page, ids);
    expect.soft(middle.active).toBe('node peaks');
    await expect.soft(nodeOf(page, ids, 'peaks')).toHaveClass(/selected/);
    await pressCanvasKeys(page);
    await finish(page);
    const after = await seen(page, ids);
    judge('1 Enter, then keys', before, middle, after, ['peaks.name']);
    expect(after.stored['peaks.name']).toBe('"peaks_a"');
    // One undo step puts it back, and nothing else.
    await page.keyboard.press('Control+z');
    const undone = await seen(page, ids);
    expect(undone.stored['peaks.name']).toBeUndefined();
    expect(changes(before, undone)).toEqual([]);
  });

  test('2. Enter, then a press on the empty canvas, then keys', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'peaks', 'name').click();
    await page.keyboard.press('Control+a');
    await page.keyboard.type('peaks_b');
    await page.keyboard.press('Enter');
    await finish(page);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    judge('2 Enter, empty canvas, keys', before, middle, await seen(page, ids), ['peaks.name']);
  });

  test('3. Enter, then a press on the header of another node, then keys', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'show');
    await page.keyboard.press('Shift+1');
    await page.waitForTimeout(400);
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'show', 'label').click();
    await page.keyboard.type('x');
    await page.keyboard.press('Enter');
    const header = (await nodeOf(page, ids, 'num').locator('.bio-node-header').boundingBox())!;
    await page.mouse.click(header.x + header.width - 10, header.y + header.height / 2);
    const middle = await seen(page, ids);
    expect.soft(middle.active).toBe('node num');
    await expect.soft(nodeOf(page, ids, 'num')).toHaveClass(/selected/);
    await pressCanvasKeys(page);
    await finish(page);
    judge('3 Enter, another node header, keys', before, middle, await seen(page, ids), ['show.label']);
  });
});

test.describe('a field that goes out of sight gives the keyboard back', () => {
  test('4a. the view panned with the wheel until the node is out of sight', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    const qvalue = fieldOf(page, ids, 'peaks', 'qvalue');
    await qvalue.click();
    const box = (await qvalue.boundingBox())!;
    const far = await emptyPoint(page, { x: box.x, y: box.y });
    await page.mouse.move(far.x, far.y);
    for (let i = 0; i < 12; i += 1) await page.mouse.wheel(0, -120);
    await page.waitForTimeout(400);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    judge('4a wheel pan until out of sight, keys', before, middle, await seen(page, ids), []);
  });

  test('4b. the view panned with the middle button until the node is out of sight', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    const qvalue = fieldOf(page, ids, 'peaks', 'qvalue');
    await qvalue.click();
    await page.keyboard.type('9');
    await pan(page, 900, 0);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    const after = await seen(page, ids);
    judge('4b middle-button pan until out of sight, keys', before, middle, after, ['peaks.qvalue']);
    expect(after.stored['peaks.qvalue']).toBe('0.059');
  });

  test('4c. the view zoomed out with Ctrl and the wheel below half size, where fields are hidden', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    const qvalue = fieldOf(page, ids, 'peaks', 'qvalue');
    await qvalue.click();
    const box = (await qvalue.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.keyboard.down('Control');
    for (let i = 0; i < 12; i += 1) await page.mouse.wheel(0, 120);
    await page.keyboard.up('Control');
    await page.waitForTimeout(400);
    await expect(page.locator('.workflow-canvas-host')).toHaveAttribute('data-lod', 'low');
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    judge('4c zoomed out below half, keys', before, middle, await seen(page, ids), []);
  });

  for (const [label, button] of [['5a', 'Fit view'], ['5b', 'Zoom In']] as const) {
    test(`${label}. a press on the ${button} button of the canvas`, async ({ editorHost, page }) => {
      const ids = await open(editorHost, page);
      await frame(page, ids, 'peaks');
      const before = await seen(page, ids);
      await fieldOf(page, ids, 'peaks', 'qvalue').click();
      await page.keyboard.type('9');
      await page.getByRole('button', { name: button, exact: true }).click();
      await page.waitForTimeout(400);
      const middle = await seen(page, ids);
      expectCanvasKeyboard(middle);
      await pressCanvasKeys(page);
      await finish(page);
      judge(`${label} ${button} button, keys`, before, middle, await seen(page, ids), ['peaks.qvalue']);
    });
  }

  test('6. a field focused, then its node deselected by a selection box drawn elsewhere', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'show');
    await page.keyboard.press('Shift+1');
    await page.waitForTimeout(400);
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'show', 'label').click();
    await page.keyboard.type('y');
    const from = await emptyPoint(page);
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(from.x + 30, from.y + 20, { steps: 4 });
    await page.mouse.up();
    await expect(nodeOf(page, ids, 'show')).not.toHaveClass(/selected/);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    judge('6 selection box elsewhere, keys', before, middle, await seen(page, ids), ['show.label']);
  });
});

test.describe('a field that leaves the page gives the keyboard back', () => {
  test('7a. a field under "N more" focused, then "N more" closed', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'ops');
    const more = nodeOf(page, ids, 'ops').locator('.bio-params-toggle').first();
    await more.click();
    await expect(more).toHaveAttribute('aria-expanded', 'true');
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'ops', 'delimiter').click();
    await page.keyboard.type('-');
    await more.click();
    await expect(more).toHaveAttribute('aria-expanded', 'false');
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    const after = await seen(page, ids);
    judge('7a field under N more, N more closed, keys', before, middle, after, ['ops.delimiter']);
    expect(after.stored['ops.delimiter']).toBe('"-"');
  });

  test('7b. a field focused, then its node collapsed from the selection toolbar', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'show');
    await page.keyboard.press('Shift+1');
    await page.waitForTimeout(400);
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'show', 'label').click();
    await page.keyboard.type('z');
    await page.getByRole('toolbar', { name: 'Selection' }).getByRole('button', { name: /^Collapse/ }).click();
    await expect(nodeOf(page, ids, 'show').locator('.bio-node')).toHaveClass(/bio-node-collapsed/);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    const after = await seen(page, ids);
    judge('7b node collapsed from the toolbar, keys', before, middle, after, ['show.label']);
    expect(after.stored['show.label']).toBe('"z"');
  });

  test('8. a field focused, then another workflow tab chosen and the first chosen again', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await page.getByRole('button', { name: 'New workflow tab' }).click();
    await expect(page.locator('.workflow-tabs .wf-tab.active')).not.toContainText(NAME);
    await page.locator('.workflow-tabs .wf-tab', { hasText: NAME }).click();
    await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'peaks', 'qvalue').click();
    await page.keyboard.type('9');
    await page.locator('.workflow-tabs .wf-tab:not(.wf-tab-add):not(.wf-tab-scroll)', { hasNotText: NAME }).click();
    await expect(page.locator('.react-flow__node')).toHaveCount(0);
    await page.locator('.workflow-tabs .wf-tab', { hasText: NAME }).click();
    await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    const after = await seen(page, ids);
    judge('8 another tab and back, keys', before, middle, after, ['peaks.qvalue']);
    expect(after.stored['peaks.qvalue']).toBe('0.059');
  });

  test('9a. a field focused, then a side panel opened and closed', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'peaks', 'qvalue').click();
    await page.keyboard.type('9');
    const nodes = page.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ });
    await nodes.click();
    await expect(page.locator('.rail-panel-wrap').first()).toBeVisible();
    await nodes.click();
    await expect(page.locator('.rail-panel-wrap')).toHaveCount(0);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    judge('9a side panel opened and closed, keys', before, middle, await seen(page, ids), ['peaks.qvalue']);
  });

  test('9b. a field focused, then the command palette opened from the menu and closed', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const before = await seen(page, ids);
    await fieldOf(page, ids, 'peaks', 'qvalue').click();
    await page.keyboard.type('9');
    await page.locator('.app-menu-button').click();
    await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'View', exact: true }).hover();
    await page.getByRole('menu', { name: 'View', exact: true }).getByRole('menuitem', { name: /Open command palette/ }).click();
    const palette = page.getByRole('dialog', { name: 'Command palette' });
    await expect(palette).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(palette).toHaveCount(0);
    const middle = await seen(page, ids);
    expectCanvasKeyboard(middle);
    await pressCanvasKeys(page);
    await finish(page);
    judge('9b command palette opened and closed, keys', before, middle, await seen(page, ids), ['peaks.qvalue']);
  });
});

test.describe('the keyboard goes only to a field in sight', () => {
  test('10. Tab from the last field of a node goes round to its first field and brings it into sight', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'counts');
    const node = nodeOf(page, ids, 'counts');
    await node.locator('.bio-params-toggle').first().click();
    const first = fieldOf(page, ids, 'counts', 'group_names');
    // The first field above the canvas, the last one in sight.
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    const top = (await first.boundingBox())!;
    await pan(page, 0, pane.y - top.y - top.height - 40);
    // The last control of the node body; focused without a press, which would change a checkbox.
    const last = node.locator('.bio-node-widgets').locator('input, select, textarea, button').last();
    const lastBox = (await last.boundingBox())!;
    expect(lastBox.y + lastBox.height).toBeLessThan(pane.y + pane.height);
    const before = await seen(page, ids);
    await last.focus();
    await expect(last).toBeFocused();
    for (let i = 0; i < 4 && !(await first.evaluate(el => el === document.activeElement)); i += 1) await page.keyboard.press('Tab');
    await expect(first).toBeFocused();
    const middle = await seen(page, ids);
    test.info().annotations.push({ type: 'focus path', description: `10 Tab from the last field | keyboard after Tab: ${middle.active}${middle.activeInSight === false ? ' (out of sight)' : ' (in sight)'}` });
    expect.soft(middle.activeInSight, 'the field Tab went to is in sight').toBe(true);
    expect(changes(before, middle)).toEqual([]);
  });

  test('11a. a press on the label of a field whose box lies outside the canvas selects the node and brings the field into sight; a second press edits it', async ({ editorHost, page }) => {
    // The path the wave 4 look hit at 1024 x 700: a press near the edge of the
    // canvas landed on the label of MACS2's Qvalue, whose box lay beyond the
    // edge, and the next Shift+1 typed into it.
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const qvalue = fieldOf(page, ids, 'peaks', 'qvalue');
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    const box = (await qvalue.boundingBox())!;
    // The field just beyond the right edge of the canvas, the start of its label on it.
    await pan(page, pane.x + pane.width - box.x + 2, 0);
    expect((await qvalue.boundingBox())!.x).toBeGreaterThanOrEqual(pane.x + pane.width);
    const label = nodeOf(page, ids, 'peaks').locator('[data-widget="qvalue"] .bio-widget-label');
    const at = (await label.boundingBox())!;
    expect(at.x + 8).toBeLessThan(pane.x + pane.width);
    await finish(page);
    await expect(nodeOf(page, ids, 'peaks')).not.toHaveClass(/selected/);
    const before = await seen(page, ids);
    const zoom = await zoomOf(page);
    await page.mouse.click(at.x + 4, at.y + at.height / 2);
    // The press is a press on the node: it selects it, and the view moves to show the field.
    const middle = await seen(page, ids);
    await expectBroughtIntoSight(page, nodeOf(page, ids, 'peaks'), qvalue, zoom, middle);
    await pressCanvasKeys(page);
    expect.soft(changes(before, await seen(page, ids)), 'keys after the first press').toEqual([]);
    // The second press, on the label now in sight, edits the field.
    const shown = (await label.boundingBox())!;
    await page.mouse.click(shown.x + 4, shown.y + shown.height / 2);
    await expect.soft(qvalue).toBeFocused();
    await page.keyboard.press('Escape');
    await finish(page);
    judge('11a press on the label of a field beyond the canvas edge, keys, second press', before, middle, await seen(page, ids), []);
  });

  test('11b. a press on a field cut by the edge of the canvas selects the node and brings the field into sight; a second press edits it', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const qvalue = fieldOf(page, ids, 'peaks', 'qvalue');
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    const box = (await qvalue.boundingBox())!;
    // Half of the field beyond the right edge of the canvas.
    await pan(page, pane.x + pane.width - box.x - box.width / 2, 0);
    const cut = (await qvalue.boundingBox())!;
    await finish(page);
    await expect(nodeOf(page, ids, 'peaks')).not.toHaveClass(/selected/);
    const before = await seen(page, ids);
    const zoom = await zoomOf(page);
    await page.mouse.click(cut.x + 6, cut.y + cut.height / 2);
    const middle = await seen(page, ids);
    await expectBroughtIntoSight(page, nodeOf(page, ids, 'peaks'), qvalue, zoom, middle);
    await pressCanvasKeys(page);
    expect.soft(changes(before, await seen(page, ids)), 'keys after the first press').toEqual([]);
    const shown = (await qvalue.boundingBox())!;
    await page.mouse.click(shown.x + 6, shown.y + shown.height / 2);
    await expect.soft(qvalue).toBeFocused();
    await page.keyboard.press('Escape');
    await finish(page);
    judge('11b press on a field cut by the canvas edge, keys, second press', before, middle, await seen(page, ids), []);
  });

  test('11c. a press on a check box cut by the edge of the canvas does not turn it over but brings it into sight; a second press does', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'show');
    const flag = fieldOf(page, ids, 'show', 'show_type');
    await expect(flag).toHaveAttribute('type', 'checkbox');
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    const box = (await flag.boundingBox())!;
    // Half of the check box beyond the right edge of the canvas.
    await pan(page, pane.x + pane.width - box.x - box.width / 2, 0);
    const cut = (await flag.boundingBox())!;
    expect(cut.x + cut.width).toBeGreaterThan(pane.x + pane.width);
    await finish(page);
    await expect(nodeOf(page, ids, 'show')).not.toHaveClass(/selected/);
    const before = await seen(page, ids);
    const zoom = await zoomOf(page);
    await page.mouse.click(cut.x + 3, cut.y + cut.height / 2);
    const middle = await seen(page, ids);
    await expectBroughtIntoSight(page, nodeOf(page, ids, 'show'), flag, zoom, middle);
    expect.soft(changes(before, middle), 'the press changed a parameter').toEqual([]);
    await pressCanvasKeys(page);
    expect.soft(changes(before, await seen(page, ids)), 'keys after the first press').toEqual([]);
    // The second press, on the check box now in sight, turns it over, once.
    const wasChecked = await flag.isChecked();
    const shown = (await flag.boundingBox())!;
    await page.mouse.click(shown.x + shown.width / 2, shown.y + shown.height / 2);
    await expect.soft(flag).toBeChecked({ checked: !wasChecked });
    await finish(page);
    judge('11c press on a check box cut by the canvas edge, keys, second press', before, middle, await seen(page, ids), ['show.show_type']);
  });
});

test.describe('while the user edits a field', () => {
  test('12. every key goes to the field and the canvas shortcuts stay off; a choice list still takes a press and its keys', async ({ editorHost, page }) => {
    const ids = await open(editorHost, page);
    await frame(page, ids, 'peaks');
    const camera = () => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
    const before = await seen(page, ids);
    const name = fieldOf(page, ids, 'peaks', 'name');
    await name.click();
    await page.keyboard.press('End');
    const view = await camera();
    await page.keyboard.type('x');
    // Fit and Delete are canvas shortcuts; in the field they are text and editing.
    await page.keyboard.press('Shift+1');
    await page.keyboard.press('Backspace');
    await expect(name).toBeFocused();
    await expect(name).toHaveValue('NAx');
    expect(await camera()).toBe(view);
    await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
    await page.keyboard.press('Enter');
    // A choice list in sight takes the focus from a press, and its keys choose.
    const format = fieldOf(page, ids, 'peaks', 'format');
    await format.click();
    await expect(format).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await expect(format).toHaveValue('BAM');
    await finish(page);
    const after = await seen(page, ids);
    expect(after.stored['peaks.name']).toBe('"NAx"');
    expect(after.stored['peaks.format']).toBe('"BAM"');
    expect(changes(before, after).filter(line => !/ peaks\.(name|format):/.test(line))).toEqual([]);
  });
});

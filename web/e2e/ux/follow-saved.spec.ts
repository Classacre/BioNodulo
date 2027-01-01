import type { Page, Request } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';

// The hosted editor in an ordinary browser tab, against a made-up website: the
// open workflow changes there, and a run is started, while the tab is open.

interface Step { id: string; type: string; position: [number, number]; params: Record<string, unknown>; title?: string }
const ID = '00000000-0000-4000-8000-00000000f011';
const RUN = '00000000-0000-4000-8000-00000000f012';
const account = { id: 'u-follow', name: 'Ana', email: 'ana@example.test' };
const team = { id: 'team-follow', name: 'Lab' };
const objectInfo = {
  input_file: { id: 'input_file', display_name: 'Input File', category: 'Input', input_types: { required: { file: { type: 'STRING' } } }, return_types: ['FILE'], return_names: ['file'] },
  trim: { id: 'trim', display_name: 'Trim Reads', category: 'QC', input_types: { required: { reads: { type: 'FILE' }, threads: { type: 'INT', default: 4 } } }, return_types: ['FILE'], return_names: ['trimmed'] },
  count: { id: 'count', display_name: 'Count Reads', category: 'QC', input_types: { required: { reads: { type: 'FILE' } } }, return_types: ['TABLE'], return_names: ['counts'] },
};
const reads: Step = { id: 'reads', type: 'input_file', position: [0, 60], params: { file: 'https://example.test/reads.fq' } };
const trim: Step = { id: 'trim', type: 'trim', position: [330, 60], params: { threads: 4 } };
const count: Step = { id: 'count', type: 'count', position: [660, 60], params: {} };

/** The website's row, its audit log and its runs, and what the editor asked. */
function website(editorHost: EditorHost) {
  let clock = Date.parse('2027-01-01T08:00:00.000Z');
  let nodes: Step[] = [reads, trim];
  let updatedAt = new Date(clock).toISOString();
  let entries: unknown[] = [];
  let run: Record<string, unknown> | null = null;
  const asked: string[] = [];
  const noted = (answer: (request: Request) => unknown) => (request: Request) => {
    const url = new URL(request.url());
    asked.push(`${request.method()} ${url.pathname}`);
    return answer(request);
  };
  const row = () => ({
    id: ID, name: 'Reads of plate 7', description: '', updatedAt,
    definition: { version: '2.0', app: 'bionodulo', nodes, outputs: {}, parameters: [], edges: nodes.slice(1).map((node, index) => ({
      id: `e-${node.id}`, from: { node: nodes[index].id, output: ['file', 'trimmed'][index] }, to: { node: node.id, input: 'reads' } })) },
  });
  const data = (value: unknown) => ({ success: true, data: value });
  editorHost.api({
    '/config': { editorMode: true, user: account, team, accountUrl: null, clerkPublishableKey: null },
    '/me': data({ ...account, team }),
    '/object_info': objectInfo,
    '/workflows': () => data([row()]),
    [`/workflows/${ID}`]: noted(request => (request.method() === 'PUT' ? { success: false, error: 'Workflow changed since it was opened.' } : data(row()))),
    [`/workflows/${ID}/pulse`]: noted(() => data({ updatedAt, lastRunAt: run?.createdAt ?? null })),
    [`/workflows/${ID}/audit`]: noted(() => data({ entries, next: null })),
    '/runs': noted(() => data(run ? [run] : [])),
    [`/runs/${RUN}`]: () => ({ ...run, logs: '', logsLength: 0, errorMessage: null,
      workflowContext: { schemaVersion: 1, workflowName: 'Reads of plate 7', executionNodeIds: nodes.map(node => node.id) } }),
    [`/runs/${RUN}/events`]: request => {
      const after = Number(new URL(request.url()).searchParams.get('after_seq') ?? 0);
      const events = [[1, 'node_start', 'reads'], [2, 'node_complete', 'reads'], [3, 'node_start', 'trim']]
        .filter(([seq]) => Number(seq) > after).map(([seq, type, node]) => ({ seq, type, payload: { node_id: node }, createdAt: new Date(clock).toISOString() }));
      return data({ events, nextAfterSeq: 3, truncated: false });
    },
  });
  return {
    row,
    /** Takes a save as the website does: only from the newest revision. */
    take: (request: Request) => {
      const body = request.postDataJSON() as { expectedUpdatedAt: string; definition: { nodes: Step[] } };
      if (body.expectedUpdatedAt !== updatedAt) return false;
      clock += 1_000;
      updatedAt = new Date(clock).toISOString();
      nodes = body.definition.nodes;
      return true;
    },
    asked: (path: string) => asked.filter(line => line === `GET /api${path}`).length,
    saves: () => asked.filter(line => line.startsWith('PUT')).length,
    chatGptSaves: (next: Step[]) => {
      clock += 60_000;
      nodes = next;
      updatedAt = new Date(clock).toISOString();
      entries = [{ id: `a${clock}`, at: new Date(clock + 50).toISOString(), action: 'update', person: 'Ana', mine: true, app: 'ChatGPT', assistant: true, runId: null, notes: [],
        changes: { added: [{ id: 'count', type: 'count' }], removed: [], changed: [], linksAdded: 1, linksRemoved: 0, moved: 0 } }];
    },
    chatGptRuns: () => {
      clock += 60_000;
      const at = new Date(clock).toISOString();
      run = { id: RUN, workflowId: ID, workflowName: 'Reads of plate 7', status: 'running', createdAt: at, startedAt: at, completedAt: null, durationMs: null, creditsUsed: null, mine: true };
    },
  };
}

const step = (page: Page, id: string) => page.locator(`.bio-node[data-node-id="${id}"]`);
const pulse = `/workflows/${ID}/pulse`;

async function open(editorHost: EditorHost, page: Page) {
  const site = website(editorHost);
  await page.addInitScript(() => {
    let hidden = false;
    Object.defineProperty(document, 'hidden', { get: () => hidden });
    Object.assign(window, { setHidden: (value: boolean) => { hidden = value; document.dispatchEvent(new Event('visibilitychange')); } });
  });
  await editorHost.open();
  await expect(step(page, 'trim')).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => site.asked(pulse), { timeout: 20_000 }).toBeGreaterThan(0);
  return site;
}
const setHidden = (page: Page, hidden: boolean) => page.evaluate(value => (window as unknown as { setHidden: (next: boolean) => void }).setHidden(value), hidden);

for (const [theme, width] of [['light', 1280], ['dark', 700]] as const) {
  test(`what ChatGPT changes shows in the open tab, and the notice leads to what it did (${theme}, ${width})`, async ({ editorHost, page }, testInfo) => {
    await page.setViewportSize({ width, height: 800 });
    await page.emulateMedia({ colorScheme: theme });
    const site = await open(editorHost, page);
    await step(page, 'trim').locator('.bio-node-header').click();
    const camera = await page.locator('.react-flow__viewport').getAttribute('style');
    site.chatGptSaves([reads, trim, count]);

    await expect(step(page, 'count')).toBeVisible({ timeout: 12_000 });
    await expect(page.getByText('ChatGPT changed this workflow')).toBeVisible();
    // The view and the selection stay.
    expect(await page.locator('.react-flow__viewport').getAttribute('style')).toBe(camera);
    await expect(page.locator('.react-flow__node.selected')).toHaveAttribute('data-id', 'trim');
    await page.screenshot({ path: testInfo.outputPath(`changed-${theme}-${width}.png`) });
    expect(site.saves()).toBe(0);

    await page.getByRole('button', { name: 'Show what changed' }).click();
    const log = page.getByRole('dialog', { name: 'Audit log' });
    await expect(log.getByRole('listitem').first()).toContainText('AI: ChatGPT');
    await page.screenshot({ path: testInfo.outputPath(`changed-log-${theme}-${width}.png`) });
    await page.keyboard.press('Escape');
    await expect(log).toHaveCount(0);
    await page.keyboard.press('Control+z');
    await expect(step(page, 'count')).toHaveCount(0);
    await expect(step(page, 'trim')).toBeVisible();
    await expect(page.getByText('That took back what was changed elsewhere')).toBeVisible();
    await page.waitForTimeout(500);
    await page.screenshot({ path: testInfo.outputPath(`took-back-${theme}-${width}.png`) });
    await page.getByRole('button', { name: 'Redo', exact: true }).click();
    await expect(step(page, 'count')).toBeVisible();
  });
}

test('a proposal of the assistant made before ChatGPT saved leaves what ChatGPT did', async ({ editorHost, page }, testInfo) => {
  const site = await open(editorHost, page);
  await page.route(url => url.pathname === `/api/workflows/${ID}`, async route => {
    if (route.request().method() !== 'PUT') return route.fallback();
    const taken = site.take(route.request());
    return route.fulfill({ status: taken ? 200 : 409, json: taken ? { success: true, data: { ...site.row(), version: 1 } } : { success: false, error: 'Workflow changed since it was opened.' } });
  });
  let answer!: () => void;
  const answered = new Promise<void>(resolve => { answer = resolve; });
  await page.route(url => url.pathname === '/api/ai/chat/stream', async route => {
    await answered;
    const events = [
      { type: 'propose_changes', content: '', description: 'Uses 8 threads.', workflow: {
        name: 'Reads of plate 7', nodes: [reads, { ...trim, params: { threads: 8 } }], edges: [{ id: 'e-trim', from: { node: 'reads', output: 'file' }, to: { node: 'trim', input: 'reads' } }] } },
      { type: 'reply', content: 'Done.' },
    ];
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: `${events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('')}data: [DONE]\n\n` });
  });
  await page.locator('.topbar .btn-ai').click();
  const box = page.locator('.ai-drawer .ai-input-row input[type="text"]');
  await box.fill('Use 8 threads');
  await box.press('Enter');
  site.chatGptSaves([reads, trim, count]);
  await expect(step(page, 'count')).toBeVisible({ timeout: 15_000 });
  answer();
  await page.getByRole('button', { name: 'Apply Changes' }).click();
  await expect(step(page, 'trim').getByRole('textbox', { name: 'threads' })).toHaveValue('8');
  await expect(step(page, 'count')).toBeVisible();
  await expect.poll(() => site.row().definition.nodes.map(node => [node.id, node.params.threads]), { timeout: 10_000 })
    .toEqual([['reads', undefined], ['trim', 8], ['count', undefined]]);
  await page.screenshot({ path: testInfo.outputPath('proposal-worked-in.png') });
});

test('an unsaved change is kept, and the person chooses', async ({ editorHost, page }, testInfo) => {
  const site = await open(editorHost, page);
  // The change is made and, before its save goes out, the workflow moved.
  site.chatGptSaves([reads, trim, count]);
  const threads = step(page, 'trim').getByRole('textbox', { name: 'threads' });
  await threads.fill('12');
  await threads.press('Enter');
  await expect(page.getByRole('button', { name: 'Load latest' })).toBeVisible({ timeout: 15_000 });
  await expect(threads).toHaveValue('12');
  await expect(step(page, 'count')).toHaveCount(0);
  await expect(page.getByText('ChatGPT changed this workflow')).toHaveCount(0);
  const before = site.asked(`/workflows/${ID}`);
  await page.waitForTimeout(9_000);
  expect(site.asked(`/workflows/${ID}`)).toBe(before);
  await expect(page.getByRole('button', { name: 'Load latest' })).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('conflict.png') });
  // Undo, to look at what was there before: the choice is still open, and Redo brings the change back.
  await page.keyboard.press('Control+z');
  await expect(threads).toHaveValue('4');
  await page.waitForTimeout(9_000);
  await expect(page.getByRole('button', { name: 'Load latest' })).toBeVisible();
  await expect(step(page, 'count')).toHaveCount(0);
  await page.keyboard.press('Control+y');
  await expect(threads).toHaveValue('12');
});

test('it waits while a field is typed in', async ({ editorHost, page }, testInfo) => {
  const site = await open(editorHost, page);
  const threads = step(page, 'trim').getByRole('textbox', { name: 'threads' });
  await threads.fill('1');
  const asked = site.asked(pulse);
  site.chatGptSaves([reads, trim, count]);
  await expect.poll(() => site.asked(pulse), { timeout: 20_000 }).toBeGreaterThan(asked + 1);
  await expect(threads).toHaveValue('1');
  await expect(threads).toBeFocused();
  await expect(step(page, 'count')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('waits-while-typing.png') });
  // Escape puts back what the field held: nothing is under way any more.
  await threads.press('Escape');
  await expect(step(page, 'count')).toBeVisible({ timeout: 3_000 });
});

test('a hidden tab asks nothing, and a run started elsewhere shows when it is seen', async ({ editorHost, page }, testInfo) => {
  const site = await open(editorHost, page);
  await setHidden(page, true);
  const asked = site.asked(pulse);
  await page.waitForTimeout(10_000);
  expect(site.asked(pulse)).toBe(asked);
  site.chatGptRuns();
  await setHidden(page, false);
  await expect(step(page, 'trim')).toHaveAttribute('data-status', 'running', { timeout: 12_000 });
  await expect(step(page, 'reads')).toHaveAttribute('data-status', 'completed');
  await page.screenshot({ path: testInfo.outputPath('run-from-chatgpt.png') });
});

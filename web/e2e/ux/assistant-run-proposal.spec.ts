import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page, Request } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, resizeTo, VIEWPORTS } from './look';

// With the code tools off the assistant starts no run: run_workflow answers
// with a proposal, and the chat shows it as a card whose Run is the person's
// own Run. The assistant's reply is faked as the engine streams it.

const PKG = 'CP-47';
const OUT = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));

const smallCatalog = Object.fromEntries(['string_primitive', 'string_operations', 'debug'].map(id => [id, catalog[id]]));

const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Proposal', description: '', groups: [],
  nodes: [
    { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } },
    { id: 'up', type: 'string_operations', position: [360, 0], params: { operation: 'upper' }, ui: { title: 'Shout it' } },
    { id: 'dbg', type: 'debug', position: [720, 0], params: {} },
  ],
  edges: [
    { id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'up', input: 'string' } },
    { id: 'e2', from: { node: 'up', output: 'result' }, to: { node: 'dbg', input: 'value' } },
  ],
};

const ready = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
  required_packages: [], env_id: 'env', env_ready: true, execution_ready: true, installable: true,
  errors: [], has_issues: false, summary: 'Ready.',
};

interface SentWorkflow { id: string; name: string; nodes: Array<{ id: string; type: string }> }

/** What the engine streams when run_workflow proposes the run of the workflow the editor sent. */
function proposalStream(request: Request): string {
  const sent = (request.postDataJSON() as { workflow: SentWorkflow }).workflow;
  const byType = (type: string) => sent.nodes.find(node => node.type === type)!;
  const proposal = {
    action: 'run', workflow_id: sent.id, workflow_name: sent.name, steps: sent.nodes.length,
    look_at: [
      { id: byType('string_operations').id, type: 'string_operations', kind: 'code' },
      { id: byType('string_primitive').id, type: 'string_primitive', kind: 'downloads' },
    ],
    look_at_more: 0, unreadable: [], unreadable_more: 0,
  };
  const steps = [
    { type: 'tool_call', content: '', name: 'run_workflow', id: 'call_run', arguments: {}, status: 'running' },
    { type: 'tool_result', content: '', name: 'run_workflow', id: 'call_run', status: 'completed', duration_ms: 12,
      result: { status: 'ok', mutates: false, result: { status: 'awaiting_user', proposal, message: 'Nothing was started.' } } },
    { type: 'reply', content: 'I proposed the run. Look at the two steps the card lists, then press Run to start it.' },
  ];
  return `${steps.map(step => `data: ${JSON.stringify(step)}\n\n`).join('')}data: [DONE]\n\n`;
}

async function openWorkflow(editorHost: EditorHost, page: Page, posted: string[]) {
  editorHost.api({
    '/object_info': smallCatalog,
    '/manager/resolve': ready,
    '/workflow_templates': {
      templates: [{
        id: 'proposal', name: 'Proposal', filename: 'proposal.json', description: '', category: 'Testing', tags: [],
        tools: [], node_count: workflow.nodes.length,
      }],
    },
    '/workflow_templates/proposal.json': workflow,
    '/runs': (request: Request) => {
      if (request.method() !== 'POST') return {};
      posted.push(request.url());
      return { run_id: 'r-proposed', status: 'queued', name: 'Proposal', workflow_name: 'Proposal' };
    },
  });
  await editorHost.open('/?template=proposal');
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  await page.route(url => url.pathname === '/api/ai/chat/stream', route => route.fulfill({
    status: 200, headers: { 'content-type': 'text/event-stream' }, body: proposalStream(route.request()),
  }));
}

const card = (page: Page) => page.getByRole('region', { name: 'Proposed run: Proposal' });

async function shoot(page: Page, state: string) {
  mkdirSync(OUT, { recursive: true });
  const size = page.viewportSize()!;
  await page.screenshot({ path: `${OUT}${state}-${size.width}x${size.height}.png` });
}

/** The state the run tool's row shows, beside the card that says the same. */
const rowState = (page: Page) => page.locator('.ai-step-tool-call .ai-step-state');

/** The chat in each size the editor is looked at in. */
async function shootEach(page: Page, state: string) {
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await shoot(page, state);
  }
}

async function askForTheRun(page: Page) {
  await page.locator('.topbar .btn-ai').click();
  const box = page.locator('.ai-drawer .ai-input-row input[type="text"]');
  await box.fill('Run it');
  await box.press('Enter');
  await expect(card(page)).toBeVisible();
}

for (const palette of ['light', 'dark'] as const) {
  test(`the assistant proposes a run and the person starts it from the card (${palette})`, async ({ editorHost, page }) => {
    editorHost.beforeLoad(p => p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette));
    const posted: string[] = [];
    await resizeTo(page, VIEWPORTS[0]);
    await openWorkflow(editorHost, page, posted);

    await askForTheRun(page);
    expect(posted).toEqual([]);
    await expect(rowState(page)).toHaveText('Waiting for you');

    const proposal = card(page);
    const run = proposal.getByRole('button', { name: 'Run', exact: true });
    const notNow = proposal.getByRole('button', { name: 'Not now' });
    const shout = proposal.getByRole('button', { name: /^Show Shout it on the canvas/ });
    await expect(proposal).toContainText('3 steps. Run starts them as your Run button does.');
    await expect(proposal).toContainText('Look at these steps before you run it:');
    await expect(proposal.getByRole('button', { name: 'Show String on the canvas: downloads from a web address' })).toBeVisible();
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await proposal.scrollIntoViewIfNeeded();
      for (const part of [run, notNow, shout, proposal.locator('.ai-run-proposal-meta').first()]) await expectInside(part, proposal);
      await expectInside(proposal, page.locator('.ai-drawer'));
      await expectNoOverlap(run, notNow);
      await expectContrast(proposal.locator('.ai-run-proposal-step-kind').first(), 4.5);
      await expectContrast(proposal.locator('.ai-run-proposal-meta').first(), 4.5);
      await shoot(page, `card-${palette}`);
    }

    // An entry selects its node; Run and Not now are reached by Tab, with a visible focus ring.
    await shout.click();
    await expect(page.locator('.react-flow__node.selected')).toHaveCount(1);
    await run.focus();
    await page.keyboard.press('Tab');
    await expect(notNow).toBeFocused();
    expect(await notNow.evaluate(el => getComputedStyle(el).outlineStyle)).not.toBe('none');
    await page.keyboard.press('Shift+Tab');
    await expect(run).toBeFocused();

    await page.keyboard.press('Enter');
    const settledCard = page.getByRole('group', { name: 'Proposed run: Proposal' });
    await expect(settledCard).toContainText('You started run r-proposed.');
    expect(posted).toHaveLength(1);
    // The run is the person's own: the Run button stops it, and the Runs panel lists it.
    await expect(page.locator('button.run-split-main')).toHaveClass(/is-stop/);
    await expect(rowState(page)).toHaveText('Started by you');
    await shootEach(page, `started-${palette}`);
    await settledCard.getByRole('button', { name: 'Show in Runs' }).click();
    const runs = page.getByRole('complementary', { name: 'Runs' });
    await expect(runs.locator('.run-row').filter({ hasText: 'Proposal' })).toHaveCount(1);
    expect(posted).toHaveLength(1);
  });
}

for (const palette of ['light', 'dark'] as const) {
  test(`the row of a run the person put off, and of one left undecided in an earlier session, says so (${palette})`, async ({ editorHost, page }) => {
    editorHost.beforeLoad(p => p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette));
    const posted: string[] = [];
    await resizeTo(page, VIEWPORTS[0]);
    await openWorkflow(editorHost, page, posted);
    await askForTheRun(page);

    await card(page).getByRole('button', { name: 'Not now' }).click();
    const settledCard = page.getByRole('group', { name: 'Proposed run: Proposal' });
    await expect(settledCard).toContainText('Not started: you chose Not now.');
    await expect(rowState(page)).toHaveText('Not now');
    await expect(page.getByText('Waiting for you')).toHaveCount(0);
    await shootEach(page, `notnow-${palette}`);

    // The same chat, asked again and left undecided, is a past proposal after a reload.
    const box = page.locator('.ai-drawer .ai-input-row input[type="text"]');
    await box.fill('Run it again');
    await box.press('Enter');
    await expect(card(page)).toBeVisible();
    await expect(rowState(page).last()).toHaveText('Waiting for you');
    await page.reload();
    await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
    if (!(await page.locator('.ai-drawer').isVisible())) await page.locator('.topbar .btn-ai').click();
    const past = page.getByRole('group', { name: 'Proposed run: Proposal' });
    await expect(past.last()).toContainText('From an earlier session: it can no longer start a run.');
    await expect(rowState(page)).toHaveText(['Not now', 'From an earlier session']);
    await expect(page.getByText('Waiting for you')).toHaveCount(0);
    await shootEach(page, `past-${palette}`);
    expect(posted).toEqual([]);
  });
}

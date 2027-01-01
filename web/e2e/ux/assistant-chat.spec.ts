import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, resizeTo, settled } from './look';

// The assistant's chat as it is seen: an answer shows what was said with one
// line under it, and the "i" in the message field says where a message goes.

const OUT = fileURLToPath(new URL('../../test-results/ux/assistant-chat/', import.meta.url));

const SENTENCE = 'This assistant sends your messages, your workflow, attached files and the files and logs it reads to third-party AI providers on free tiers. Their terms may allow them to use this to improve their models. Do not send personal or confidential data.';

const THEMES = [
  { palette: 'light', size: { width: 1280, height: 800 } },
  { palette: 'dark', size: { width: 700, height: 800 } },
] as const;

/** The cloud editor, whose note is the sentence as it stands. */
const CLOUD = {
  '/config': {
    editorMode: true, user: { id: 'u1', name: 'Cloud User', email: 'cloud@example.com' },
    team: { id: 't1', name: 'Team' }, accountUrl: null, clerkPublishableKey: null,
  },
  '/me': { id: 'u1', name: 'Cloud User', email: 'cloud@example.com', team: { id: 't1', name: 'Team' } },
};

const status = { type: 'status', content: 'Waiting for AI response…', id: 'model-1', status: 'running' };
const STEPS = [
  status,
  { type: 'thinking', content: 'The last run failed in one step. I need the run record first, then the log of that step.' },
  { type: 'commentary', content: 'I will look at the **last run** and then read the log of the step that failed, so that I can say why.', id: 'model-1' },
  { type: 'tool_call', content: '', name: 'explain_last_failure', id: 'c1', arguments: {}, status: 'running' },
  { type: 'tool_result', content: '', name: 'explain_last_failure', id: 'c1', status: 'completed', duration_ms: 840,
    result: { status: 'ok', result: { run_id: 'run-2027-01-01-0007', failed_step: 'hisat2_align', exit_code: 1 } } },
  { type: 'tool_call', content: '', name: 'get_run_logs', id: 'c2', arguments: { run_id: 'run-2027-01-01-0007', step: 'hisat2_align' }, status: 'running' },
  { type: 'tool_result', content: '', name: 'get_run_logs', id: 'c2', status: 'error', duration_ms: 120,
    result: { status: 'error', error: 'The log of this step is no longer on this computer.' } },
  { type: 'tool_call', content: '', name: 'get_workflow_summary', id: 'c3', arguments: {}, status: 'running' },
  { type: 'tool_result', content: '', name: 'get_workflow_summary', id: 'c3', status: 'completed', duration_ms: 35,
    result: { status: 'ok', result: { steps: 6, summary: 'Trim, align, count.' } } },
];
const PROPOSAL = { type: 'propose_changes', content: '', description: 'Adds the index step that HISAT2 needs before it can align.', workflow: { nodes: [], edges: [] } };
const REPLY = { type: 'reply', content: 'The run failed in **HISAT2 align**: it was given no index.\n\n- Build one with *HISAT2 build* from your reference.\n- Connect it to the `index` input.\n\nI can add that step for you.' };

interface Feed { send: (steps: unknown[]) => void; end: () => void }

/** The assistant's stream, held open: the test sends the steps as the engine would. */
async function holdTheStream(page: Page) {
  await page.addInitScript(() => {
    const real = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (!url.includes('/api/ai/chat/stream')) return real(input, init);
      const encoder = new TextEncoder();
      let controller!: ReadableStreamDefaultController<Uint8Array>;
      const body = new ReadableStream<Uint8Array>({ start(c) { controller = c; } });
      const send = (text: string) => controller.enqueue(encoder.encode(text));
      (window as unknown as { feed: Feed }).feed = {
        send: steps => steps.forEach(step => send(`data: ${JSON.stringify(step)}\n\n`)),
        end: () => { send('data: [DONE]\n\n'); controller.close(); },
      };
      return Promise.resolve(new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } }));
    };
  });
}

const send = (page: Page, ...steps: unknown[]) => page.evaluate(list => (window as unknown as { feed: Feed }).feed.send(list), steps);
const end = (page: Page) => page.evaluate(() => (window as unknown as { feed: Feed }).feed.end());

async function openChat(editorHost: EditorHost, page: Page, palette: string, width: number, drawerWidth?: number) {
  editorHost.api(CLOUD);
  editorHost.beforeLoad(async p => {
    await p.addInitScript(([id, wide]) => {
      localStorage.setItem('bionodulo.palette', id as string);
      if (wide) localStorage.setItem('bionodulo.ai.drawerWidth', String(wide));
    }, [palette, drawerWidth] as const);
    await holdTheStream(p);
  });
  await page.setViewportSize({ width, height: 800 });
  await editorHost.open('/');
  await page.locator('.topbar .btn-ai').click();
  await expect(chat(page).locator('.ai-input-row')).toBeVisible();
  await settled(page);
}

/** The chat, wherever it is drawn: the drawer or the popped-out window. */
const chat = (page: Page) => page.locator('.ai-drawer, .ai-popout').first();
const field = (page: Page) => chat(page).locator('.ai-input-row input[type="text"]');
const mark = (page: Page) => chat(page).getByRole('link', { name: 'What is sent' });
const answer = (page: Page) => chat(page).locator('.ai-msg.assistant').last();

async function ask(page: Page, text = 'Why did my last run fail?') {
  await field(page).fill(text);
  await field(page).press('Enter');
  await expect(chat(page).locator('.ai-work-line')).not.toHaveCount(0);
}

async function shoot(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: `${OUT}${name}.png` });
}

const box = async (locator: Locator) => (await locator.boundingBox())!;

/** The tooltip is whole inside the window and holds the sentence and nothing else. */
async function expectWholeTooltip(page: Page) {
  const tooltip = page.getByRole('tooltip');
  await expect(tooltip).toHaveText(SENTENCE);
  await expect.poll(async () => tooltip.evaluate(el => {
    const r = el.getBoundingClientRect();
    return getComputedStyle(el).visibility === 'visible' && r.left >= 0 && r.top >= 0
      && r.right <= window.innerWidth && r.bottom <= window.innerHeight
      && el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1;
  })).toBe(true);
  // On top of whatever is there: its own middle is not covered.
  expect(await tooltip.evaluate(el => Number(getComputedStyle(el).zIndex) >= 1600)).toBe(true);
}

for (const { palette, size } of THEMES) {
  test(`an answer shows what was said, with one line that opens (${palette}, ${size.width})`, async ({ editorHost, page }) => {
    await openChat(editorHost, page, palette, size.width);
    await ask(page);
    const name = (state: string) => `${state}-${palette}-${size.width}`;

    await send(page, ...STEPS.slice(0, 4));
    const live = answer(page).locator('.ai-work-line');
    await expect(live.getByRole('status')).toHaveText('Explain last failure');
    await expect(answer(page).locator('li')).toHaveCount(0);
    await expectInside(live.getByRole('button', { name: 'Stop' }), answer(page));
    await expectNoOverlap(live.getByRole('status'), live.locator('.ai-work-time'));
    await expectContrast(live.getByRole('status'), 4.5);
    await expectContrast(live.getByRole('button', { name: 'Stop' }), 4.5);
    await shoot(page, name('working'));

    await live.getByRole('button', { name: 'Details' }).click();
    // The tool has answered: the line does not name it as if it still ran.
    await send(page, STEPS[4]);
    await expect(live.getByRole('status')).toHaveText('Thinking');
    await send(page, ...STEPS.slice(5), PROPOSAL, { type: 'reply_delta', content: REPLY.content, id: 'model-2' });
    await expect(answer(page)).toContainText('I can add that step for you.');
    await expect(live.getByRole('status')).toHaveText('Writing the answer');
    await shoot(page, name('working-open'));
    await live.getByRole('button', { name: 'Details' }).click();

    // Nothing jumps when the work ends: the line stays where it is in the answer.
    await send(page, { ...REPLY, id: 'model-2' });
    await expect(answer(page).locator('.ai-work-doing')).toBeVisible();
    const before = { answer: await box(answer(page)), line: await box(live) };
    await end(page);
    const line = live.getByRole('button', { name: /^Used 3 tools · 1 failed · \d+ s$/ });
    await expect(line).toHaveAttribute('aria-expanded', 'false');
    const after = { answer: await box(answer(page)), line: await box(live) };
    expect(Math.abs(after.answer.width - before.answer.width)).toBeLessThan(1);
    expect(Math.abs(after.answer.height - before.answer.height)).toBeLessThan(1);
    expect(Math.abs((after.line.y - after.answer.y) - (before.line.y - before.answer.y))).toBeLessThan(1);

    // Reply, then the proposal, then the line.
    const [reply, proposal] = [answer(page).locator('.ai-step-reply'), answer(page).locator('.ai-step-propose')];
    expect((await box(proposal)).y).toBeGreaterThanOrEqual((await box(reply)).y + (await box(reply)).height);
    expect((await box(live)).y).toBeGreaterThanOrEqual((await box(proposal)).y + (await box(proposal)).height);
    await line.scrollIntoViewIfNeeded();
    await expectContrast(line, 4.5);
    await shoot(page, name('closed'));

    await line.click();
    await expect(answer(page).locator('.ai-step-tool-call')).toHaveCount(3);
    await answer(page).locator('.ai-step-tool-call').nth(1).getByRole('button').click();
    for (const part of await answer(page).locator('.ai-step-header, .ai-step-pre, .ai-step-commentary').all()) {
      const [inner, outer] = [await box(part), await box(answer(page))];
      expect(inner.x + inner.width).toBeLessThanOrEqual(outer.x + outer.width + 0.5);
    }
    await expectContrast(answer(page).locator('.ai-step-tool-call.failed .ai-step-state'), 4.5);
    await expectContrast(answer(page).locator('.ai-step-status'), 4.5);
    await line.evaluate(el => el.scrollIntoView({ block: 'start' }));
    await shoot(page, name('open'));

    // In the popped-out window the same chat, closed again, opens the same way.
    await chat(page).getByTitle('Open in window').click();
    await expect(page.locator('.ai-popout')).toBeVisible();
    const inWindow = answer(page).getByRole('button', { name: /^Used 3 tools/ });
    await expect(inWindow).toHaveAttribute('aria-expanded', 'false');
    await inWindow.scrollIntoViewIfNeeded();
    await shoot(page, name('popout-closed'));
    await inWindow.click();
    await inWindow.evaluate(el => el.scrollIntoView({ block: 'start' }));
    await shoot(page, name('popout-open'));
  });

  test(`a stopped answer is not empty (${palette}, ${size.width})`, async ({ editorHost, page }) => {
    await openChat(editorHost, page, palette, size.width, 320);
    await ask(page);
    await send(page, status, { type: 'commentary', content: 'I will look at the last run and then read the log of the step that failed, so that I can say why.', id: 'model-1' });
    const live = answer(page).locator('.ai-work-line');
    // What it wrote is in sight above the line, which stays one line in the narrowest drawer too.
    await expect(answer(page).locator('.ai-step-reply')).toContainText('I will look at the last run');
    await expect(live.getByRole('status')).toHaveText('Thinking');
    expect((await box(live)).height).toBeLessThanOrEqual(25);
    await expectInside(live.getByRole('button', { name: 'Stop' }), answer(page));
    await shoot(page, `working-text-${palette}-narrow`);
    await live.getByRole('button', { name: 'Stop' }).click();
    await expect(answer(page)).toContainText('Stopped by user.');
    await expect(answer(page).locator('.ai-step-reply')).toContainText('I will look at the last run');
    await shoot(page, `stopped-${palette}-narrow`);
  });

  test(`the "i" in the message field says where a message goes (${palette}, ${size.width})`, async ({ editorHost, page }) => {
    await openChat(editorHost, page, palette, size.width);
    const name = (state: string) => `${state}-${palette}-${size.width}`;
    await expect(page.getByText(SENTENCE)).toBeHidden();
    await expect(mark(page)).toHaveAccessibleDescription(SENTENCE);

    // Inside the field's box, at its right end, and the text stops before it.
    await expectInside(mark(page), field(page));
    await field(page).fill('Please look at every step of this workflow and tell me which of them is the slowest one and why');
    const clear = await field(page).evaluate(el => {
      const note = el.parentElement!.querySelector('.ai-data-note')!.getBoundingClientRect();
      return el.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight) <= note.left;
    });
    expect(clear).toBe(true);
    await shoot(page, name('field-full'));

    const opened: string[] = [];
    await page.context().route('https://bionodulo.com/**', route => {
      opened.push(route.request().url());
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<title>privacy</title>' });
    });

    await mark(page).hover();
    await expectWholeTooltip(page);
    await shoot(page, name('tooltip'));
    await page.mouse.move(5, 300);
    await expect(page.getByRole('tooltip')).toHaveCount(0);

    // Keyboard focus shows it too; Escape takes it and not the drawer.
    await field(page).press('End');
    await page.keyboard.press('Tab');
    await expect(mark(page)).toBeFocused();
    await expectWholeTooltip(page);
    await field(page).fill('');
    await mark(page).focus();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('tooltip')).toHaveCount(0);
    await expect(page.locator('.ai-drawer')).toBeVisible();

    const popup = page.context().waitForEvent('page');
    await page.keyboard.press('Enter');
    await (await popup).close();
    await page.bringToFront();
    expect(opened).toHaveLength(1);

    // The narrowest drawer, a phone, and the popped-out window.
    for (const [label, viewport] of [['narrow', { width: 420, height: 740 }], ['phone', { width: 375, height: 667 }]] as const) {
      await resizeTo(page, viewport);
      await page.mouse.move(0, 0);
      await mark(page).evaluate(el => (el as HTMLElement).blur());
      await mark(page).hover();
      await expectInside(mark(page), field(page));
      await expectWholeTooltip(page);
      await shoot(page, `tooltip-${palette}-${label}`);
    }
    await resizeTo(page, size);
    await page.mouse.move(5, 300);
    await chat(page).getByTitle('Open in window').click();
    await mark(page).hover();
    await expectWholeTooltip(page);
    await shoot(page, name('tooltip-popout'));
    await page.keyboard.press('Escape');
    await expect(page.getByRole('tooltip')).toHaveCount(0);
    await expect(page.locator('.ai-popout')).toBeVisible();
  });
}

import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, expectTextNotClipped, resizeTo, settled } from './look';

// The assistant's chat as it is seen: an answer shows what was said with one
// line under it, the "i" in the message field says where a message goes, and a
// team with private AI chooses its model beside the field.

const OUT = fileURLToPath(new URL('../../test-results/ux/assistant-chat/', import.meta.url));

const SENTENCE = 'This assistant sends your messages, your workflow, attached files and the files and logs it reads to third-party AI providers on free tiers. Their terms may allow them to use this to improve their models. Do not send personal or confidential data. When it searches the literature, it sends search words to public databases such as PubMed.';

const PRIVATE_SENTENCE = 'This assistant sends your messages, your workflow, attached files and the files and logs it reads to private AI. Nothing is stored there, and nobody trains on it. Do not send data about identifiable patients. When it searches the literature, it sends search words to public databases such as PubMed.';

const CREDITS = { remaining: 4000, monthlyCredits: 5000, usedCredits: 1000, plan: 'team' };
/** As long as the website's list, with the longest names and both ends of the prices. */
const MODELS = [
  { id: 'bionodulo-private-claude-sonnet', name: 'Claude Sonnet 5.5', maker: 'Anthropic', creditsPerAnswer: 15 },
  { id: 'bionodulo-private-claude-opus', name: 'Claude Opus 5.5', maker: 'Anthropic', creditsPerAnswer: 40 },
  { id: 'bionodulo-private-gpt-sol', name: 'GPT Sol', maker: 'OpenAI', creditsPerAnswer: 22 },
  { id: 'bionodulo-private-gpt-sol-long', name: 'GPT Sol with a longer name', maker: 'OpenAI', creditsPerAnswer: 9 },
  { id: 'bionodulo-private-grok', name: 'Grok 5', maker: 'xAI', creditsPerAnswer: 12 },
  { id: 'bionodulo-private-kimi', name: 'Kimi K3 Thinking', maker: 'Moonshot AI', creditsPerAnswer: 4 },
  { id: 'bionodulo-private-glm', name: 'GLM 5.5', maker: 'Z.ai', creditsPerAnswer: 2 },
  { id: 'bionodulo-private-glm-air', name: 'GLM 5.5 Air', maker: 'Z.ai', creditsPerAnswer: 1 },
];
const PRIVATE_AI = { private: true, models: MODELS };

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
      (window as unknown as { asked: unknown }).asked = JSON.parse(String(init?.body));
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
async function expectWholeTooltip(page: Page, sentence = SENTENCE) {
  const tooltip = page.getByRole('tooltip');
  await expect(tooltip).toHaveText(sentence);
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

  test(`a team with private AI chooses its model in the message row (${palette}, ${size.width})`, async ({ editorHost, page }) => {
    let assistant: unknown = PRIVATE_AI;
    editorHost.api({ '/billing/credits': () => ({ ...CREDITS, assistant }) });
    // The narrowest drawer.
    await openChat(editorHost, page, palette, 1280, 320);
    const button = chat(page).getByRole('button', { name: 'Claude Sonnet 5.5' });
    const menu = page.getByRole('menu', { name: 'Choose the model' });
    await expect(button).toBeVisible();

    /** Nothing in the row lies over anything else or is cut, and the field keeps room to write in. */
    const expectTidyRow = async (model: Locator) => {
      const row = chat(page).locator('.ai-input-row');
      const parts = [row.getByTitle('Attach a file'), model, field(page), row.getByRole('button', { name: 'Send' })];
      for (const [index, part] of parts.entries()) {
        await expectInside(part, chat(page).locator('.ai-drawer-footer'));
        for (const other of parts.slice(index + 1)) await expectNoOverlap(part, other);
      }
      await expectTextNotClipped(model.locator('span').first());
      await expectContrast(model, 4.5);
      expect((await box(field(page))).width).toBeGreaterThan(200);
    };
    /** The open menu is whole inside the window, clear of its button, and every model in it can be read and reached. */
    const expectWholeMenu = async (chosen: string) => {
      const rows = menu.getByRole('menuitemradio');
      const note = menu.getByText('Private AI. Nothing you send is stored.');
      await expect(rows).toHaveText(MODELS.map(({ name, maker, creditsPerAnswer: n }) => `${name} ${maker} about ${n} credit${n === 1 ? '' : 's'} an answer`));
      const checked = menu.getByRole('menuitemradio', { checked: true });
      await expect(checked).toHaveAccessibleName(new RegExp(`^${chosen}`));
      await expect(checked).toBeFocused();
      const [at, window] = [await box(menu), page.viewportSize()!];
      expect(at.x >= 0 && at.y >= 0 && at.x + at.width <= window.width && at.y + at.height <= window.height).toBe(true);
      await expectNoOverlap(menu, chat(page).locator('.ai-model-button'));
      expect(await menu.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
      await page.keyboard.press('Home');
      for (let index = 0; index < MODELS.length; index += 1) {
        const row = rows.nth(index);
        await expect(row).toBeFocused();
        await expectInside(row, menu);
        await expectNoOverlap(row, note);
        await expectTextNotClipped(row.locator('.ai-model-option'));
        for (const text of await row.locator('.ai-model-maker, .ai-model-cost').all()) await expectContrast(text, 4.5);
        await page.keyboard.press('ArrowDown');
      }
      // Round again: the first one is back in sight.
      await expect(rows.first()).toBeFocused();
      await expectInside(rows.first(), menu);
      await expectInside(note, menu);
      await expectContrast(note, 4.5);
    };

    await expectTidyRow(button);
    await shoot(page, `private-${palette}-narrow`);
    await button.click();
    await expectWholeMenu('Claude Sonnet 5.5');
    await shoot(page, `private-${palette}-narrow-menu`);
    // Escape is the menu's: the drawer stays, and the focus is back on the button.
    await page.keyboard.press('Escape');
    await expect(menu).toHaveCount(0);
    await expect(button).toBeFocused();
    await mark(page).hover();
    await expectWholeTooltip(page, PRIVATE_SENTENCE);
    await shoot(page, `private-${palette}-narrow-tooltip`);
    await page.mouse.move(5, 300);

    // By the keyboard: open at the chosen model, down, choose.
    await button.focus();
    await page.keyboard.press('Enter');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    const chosen = chat(page).getByRole('button', { name: 'Claude Opus 5.5' });
    await expect(chosen).toBeFocused();
    await expectTidyRow(chosen);
    // A phone, and a window so low that the models have to scroll.
    for (const small of [{ width: 375, height: 667 }, { width: 420, height: 420 }]) {
      await resizeTo(page, small);
      await expectTidyRow(chosen);
      await chosen.click();
      await expectWholeMenu('Claude Opus 5.5');
      await shoot(page, `private-${palette}-${small.width}x${small.height}-menu`);
      await page.keyboard.press('Escape');
    }
    await resizeTo(page, size);

    await chat(page).getByTitle('Open in window').click();
    await expect(page.locator('.ai-popout')).toBeVisible();
    await expectTidyRow(chosen);
    await shoot(page, `private-${palette}-${size.width}-popout`);
    await chosen.click();
    await expectWholeMenu('Claude Opus 5.5');
    await shoot(page, `private-${palette}-${size.width}-popout-menu`);
    await page.keyboard.press('Escape');
    await expect(page.locator('.ai-popout')).toBeVisible();

    // The question names the model and the team. Private AI refuses, because the plan has ended: its own words, and the
    // account is asked again, so the button goes and the "i" says what holds now.
    await ask(page);
    expect(await page.evaluate(() => (window as unknown as { asked: unknown }).asked))
      .toMatchObject({ assistant_model: 'bionodulo-private-claude-opus', team_id: 't1' });
    assistant = { private: false, models: [] };
    const refused = 'Private AI: this team is not on a paid plan, so it has no private AI. Nothing was sent.';
    await send(page, { type: 'error', content: refused, status: 'error' });
    await end(page);
    await expect(answer(page).getByRole('alert')).toHaveText(refused);
    await expect(chat(page).locator('.ai-model-button')).toHaveCount(0);
    await expect(mark(page)).toHaveAccessibleDescription(SENTENCE);
    await shoot(page, `private-${palette}-${size.width}-ended`);
  });
}

test('the chosen model is still chosen after a reload, and a team without private AI has no button', async ({ editorHost, page }) => {
  let assistant: unknown = PRIVATE_AI;
  editorHost.api({ '/billing/credits': () => ({ ...CREDITS, assistant }) });
  // The fixture empties the settings at each load; this page keeps them.
  await page.addInitScript(() => {
    const kept = sessionStorage.getItem('kept-settings');
    if (kept) localStorage.setItem('bionodulo.settings', kept);
  });
  await openChat(editorHost, page, 'light', 1280, 320);
  await chat(page).getByRole('button', { name: 'Claude Sonnet 5.5' }).click();
  await page.getByRole('menuitemradio', { name: /^Claude Opus 5\.5/ }).click();
  await expect(chat(page).getByRole('button', { name: 'Claude Opus 5.5' })).toBeVisible();

  const reload = async () => {
    await page.evaluate(() => sessionStorage.setItem('kept-settings', localStorage.getItem('bionodulo.settings')!));
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#bn-boot').waitFor({ state: 'detached' });
    await page.locator('.topbar .btn-ai').click();
    await expect(field(page)).toBeVisible();
  };
  await reload();
  await expect(chat(page).getByRole('button', { name: 'Claude Opus 5.5' })).toBeVisible();

  assistant = { private: false, models: [] };
  const answered = page.waitForResponse('**/api/billing/credits');
  await reload();
  await answered;
  await expect(mark(page)).toHaveAccessibleDescription(SENTENCE);
  await expect(chat(page).locator('.ai-model-button')).toHaveCount(0);
  // Everything in one line, as before.
  const [clip, sent] = [await box(chat(page).getByTitle('Attach a file')), await box(chat(page).getByRole('button', { name: 'Send' }))];
  expect(Math.abs(clip.y - sent.y)).toBeLessThan(1);
  await shoot(page, 'free-light-narrow');
});

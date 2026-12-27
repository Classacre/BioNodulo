import { test, expect, type Browser, type BrowserContext, type Page, type WebSocketRoute } from '@playwright/test';

// Two people on the app's own backend, each in a browser profile of their own:
// real sign-in, real rooms, the real collaboration socket. Nothing is stubbed,
// so these need the backend the suite is started with.

interface StoredWorkflow {
  id: string;
  name: string;
  nodes: Array<{ id: string }>;
  parameters?: Array<{ name: string; value?: unknown }>;
  comments?: Array<{ id: string; content: string }>;
}

const text = (id: string, y: number, value: string) => ({ id, type: 'string_primitive', position: [80, y], params: { value } });

/** A workflow of the person's own, as a desktop or self-hosted editor restores it from this browser. */
function workflow(id: string, name: string, nodes: object[], more: object = {}) {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], groups: [], outputs: {}, parameters: [], ...more };
}

const hostWorkflow = (id: string) => workflow(id, 'Trim and QC', [text(`string_primitive_${id}_1`, 120, 'reads_R1.fastq.gz')], {
  parameters: [{ name: 'threads', type: 'INT', value: 8 }],
  comments: [{
    id: `comment-${id}`, workflow_id: id, node_id: null, parent_id: null, user_id: 'host', user_name: 'Ada Host',
    user_color: '#3b82f6', content: 'check adapter content before the run', resolved: false,
    created_at: '2026-11-26T08:00:00.000Z', updated_at: '2026-11-26T08:00:00.000Z', replies: [],
  }],
});

async function person(browser: Browser, baseURL: string | undefined, tabs: object[]): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ baseURL, viewport: { width: 1280, height: 800 } });
  await context.addInitScript(stored => {
    localStorage.setItem('bionodulo.language', 'en');
    // Once: a reload or a link opened later must find what the editor stored since.
    if (stored.length === 0 || localStorage.getItem('e2e.seeded')) return;
    localStorage.setItem('e2e.seeded', '1');
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: stored, activeIndex: 0 }));
  }, tabs);
  return { context, page: await context.newPage() };
}

async function open(page: Page, path: string) {
  await page.goto(path, { waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  await page.locator('.react-flow__pane').first().waitFor();
}

async function signIn(page: Page, name: string) {
  const dialog = page.getByRole('dialog').first();
  await dialog.locator('input[type="text"]').first().fill(name);
  await dialog.locator('.btn-primary').first().click();
}

/** Creates a room for the workflow on screen and returns its invitation. */
async function createLink(page: Page, name: string): Promise<{ workflow_id: string; invite_token: string }> {
  const answered = page.waitForResponse(response => /\/api\/collab\/rooms$/.test(new URL(response.url()).pathname)
    && response.request().method() === 'POST');
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Create collaboration link' }).click();
  await signIn(page, name);
  const room = await (await answered).json() as { workflow_id: string; invite_token: string };
  await closeShareDialog(page);
  await expect(page.locator('.collab-badge')).toContainText('Live');
  return room;
}

/** The dialog with the link, which opens once a link was made. */
async function closeShareDialog(page: Page) {
  await expect(page.getByRole('dialog', { name: 'Share workflow' })).toBeVisible();
  await page.keyboard.press('Escape');
}

/** The tabs as this browser stores them, once the write that follows a change has been made. */
function storedTabs(page: Page): Promise<StoredWorkflow[]> {
  return page.evaluate(() => (JSON.parse(localStorage.getItem('bionodulo.local.workflows') || '{"workflows":[]}') as {
    workflows: StoredWorkflow[];
  }).workflows);
}

/** What the backend's room holds, read with this person's sign-in. */
function roomOf(page: Page, workflowId: string) {
  return page.evaluate(async id => {
    const token = localStorage.getItem('bionodulo_auth_token');
    const response = await fetch(`/api/collab/workflows/${encodeURIComponent(id)}/snapshot`, { headers: { Authorization: `Bearer ${token}` } });
    return (await response.json() as { snapshot: { meta: { parameters?: unknown[] }; nodes: object; comments?: object } }).snapshot;
  }, workflowId);
}

/** Adds a node the way a person does: a double-click on an empty spot of the canvas, a search, Enter. */
async function addNode(page: Page, search: string) {
  const nodes = page.locator('.react-flow__node');
  const before = await nodes.count();
  const spot = await page.evaluate(() => {
    const pane = document.querySelector('.react-flow__pane')!;
    const rect = pane.getBoundingClientRect();
    for (const [fx, fy] of [[0.55, 0.8], [0.7, 0.6], [0.3, 0.85], [0.8, 0.75], [0.5, 0.15]]) {
      const x = rect.left + rect.width * fx;
      const y = rect.top + rect.height * fy;
      if (document.elementFromPoint(x, y) === pane) return { x, y };
    }
    return null;
  });
  expect(spot, 'an empty spot on the canvas').not.toBeNull();
  await page.mouse.dblclick(spot!.x, spot!.y);
  await page.locator('.quick-add-input').waitFor();
  await page.keyboard.type(search);
  await page.locator('.quick-add-list [role="option"]').first().waitFor();
  await page.keyboard.press('Enter');
  await expect(nodes).toHaveCount(before + 1);
}

/**
 * The person's collaboration socket goes through this line, which can fall
 * silent: the socket that is open then stays open for the page, and nothing
 * gets through in either direction any more, as when a network goes away
 * without a word. A socket opened later works.
 */
async function roomLine(page: Page) {
  interface Socket { silent: boolean; seen: Array<'edit' | 'request' | 'answer'> }
  const sockets: Socket[] = [];
  // The first two bytes: a sync message, and its step.
  const note = (socket: Socket, message: string | Buffer, steps: Partial<Record<number, Socket['seen'][number]>>) => {
    const step = typeof message === 'string' || message[0] !== 0 ? undefined : steps[message[1]];
    if (step) socket.seen.push(step);
  };
  await page.routeWebSocket(/\/ws\/collab\//, ws => {
    const socket: Socket = { silent: false, seen: [] };
    sockets.push(socket);
    const server = ws.connectToServer();
    ws.onMessage(message => {
      if (socket.silent) return;
      note(socket, message, { 0: 'request', 2: 'edit' });
      server.send(message);
    });
    server.onMessage(message => {
      if (socket.silent) return;
      note(socket, message, { 1: 'answer' });
      ws.send(message);
    });
  });
  return {
    fallSilent: () => sockets.forEach(socket => { socket.silent = true; }),
    /** Whether the room answered a state request that was sent after the last edit on the socket opened last. */
    editConfirmed: () => {
      const seen = sockets.at(-1)?.seen ?? [];
      const last = seen.lastIndexOf('edit');
      const request = last < 0 ? -1 : seen.indexOf('request', last);
      return request >= 0 && seen.includes('answer', request);
    },
  };
}

/**
 * Reloads the page and starts the session again for the workflow on screen:
 * the browser still has the person's sign-in. The dialog with the link opens
 * after it, or waits behind a question.
 */
async function reloadAndCreateLink(page: Page, whileAway?: () => Promise<void>) {
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  await expect(page.locator('.react-flow__node')).toHaveCount(2);
  await whileAway?.();
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Create collaboration link' }).click();
}

const question = (page: Page) => page.getByRole('dialog', { name: 'Two versions of this workflow' });

/** The person of this name in the room, by the backend's list of who is there; null when they are not. */
function personIn(page: Page, workflowId: string, name: string): Promise<string | null> {
  return page.evaluate(async ([id, who]) => {
    const headers = { Authorization: `Bearer ${localStorage.getItem('bionodulo_auth_token')}` };
    const { users } = await (await fetch('/api/collab/presence', { headers })).json() as {
      users: Array<{ user_id: string; name: string; workflow_id: string }>;
    };
    return users.find(user => user.workflow_id === id && user.name === who)?.user_id ?? null;
  }, [workflowId, name] as const);
}

/** The host gives somebody this role in the room, as the people list does. */
function setRole(page: Page, workflowId: string, userId: string, role: 'viewer' | 'editor'): Promise<number> {
  return page.evaluate(async body => (await fetch('/api/collab/share', {
    method: 'POST',
    headers: { Authorization: `Bearer ${localStorage.getItem('bionodulo_auth_token')}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })).status, { workflow_id: workflowId, user_id: userId, role });
}

/** The role somebody has in the room, by the backend's list of roles. */
function roleOf(page: Page, workflowId: string, userId: string): Promise<string | null> {
  return page.evaluate(async ([id, who]) => {
    const headers = { Authorization: `Bearer ${localStorage.getItem('bionodulo_auth_token')}` };
    const { shares } = await (await fetch(`/api/collab/shares/${encodeURIComponent(id)}`, { headers })).json() as {
      shares: Array<{ user_id: string; role: string }>;
    };
    return shares.find(share => share.user_id === who)?.role ?? null;
  }, [workflowId, userId] as const);
}

/** Ends the session, so the backend stops asking the next spec's editor for a sign-in. */
async function stopSession(page: Page) {
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Stop collaboration' }).click();
  await expect(page.locator('.collab-badge')).not.toContainText('Live');
}

test.describe('a collaboration room on the app\'s own backend', () => {
  test.describe.configure({ mode: 'serial', timeout: 90_000 });

  test('a host keeps the parameters and comments of its workflow through Create link, and the room gets them', async ({ browser, baseURL }) => {
    const host = await person(browser, baseURL, [hostWorkflow('e2e-host-keeps')]);
    await open(host.page, '/');
    await createLink(host.page, 'Ada Host');

    await expect.poll(async () => (await storedTabs(host.page))[0]?.parameters).toEqual([{ name: 'threads', type: 'INT', value: 8 }]);
    // Longer than the write that follows a change of the tab: nothing takes them away after the first sync either.
    await host.page.waitForTimeout(1500);
    const [tab] = await storedTabs(host.page);
    expect(tab.id).toBe('e2e-host-keeps');
    expect(tab.parameters).toEqual([{ name: 'threads', type: 'INT', value: 8 }]);
    expect(tab.comments?.map(comment => comment.content)).toEqual(['check adapter content before the run']);
    expect(tab.nodes).toHaveLength(1);

    const room = await roomOf(host.page, 'e2e-host-keeps');
    expect(room.meta.parameters).toEqual([{ name: 'threads', type: 'INT', value: 8 }]);
    expect(Object.keys(room.comments ?? {})).toEqual(['comment-e2e-host-keeps']);
    await stopSession(host.page);
    await host.context.close();
  });

  test('a guest with a workflow of their own joins into a tab of its own, and a refused join changes nothing', async ({ browser, baseURL }) => {
    const host = await person(browser, baseURL, [hostWorkflow('e2e-host-joined')]);
    await open(host.page, '/');
    const room = await createLink(host.page, 'Ada Host');

    const mine = workflow('e2e-guest-own', 'My analysis', [text('string_primitive_own_1', 100, 'mine 1'), text('string_primitive_own_2', 300, 'mine 2')]);
    const guest = await person(browser, baseURL, [mine]);
    await open(guest.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=${encodeURIComponent(room.invite_token)}`);
    await signIn(guest.page, 'Grace Guest');
    await expect(guest.page.locator('.collab-badge')).toContainText('Live');
    await expect(guest.page.getByRole('tab')).toHaveText([/My analysis/, /Trim and QC/]);
    // The room's workflow fills the room's tab.
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(1);
    await expect.poll(async () => (await storedTabs(guest.page)).map(tab => [tab.id, tab.name, tab.nodes.length])).toEqual([
      ['e2e-guest-own', 'My analysis', 2], ['e2e-host-joined', 'Trim and QC', 1],
    ]);
    const roomTab = (await storedTabs(guest.page))[1];
    expect(roomTab.parameters).toEqual([{ name: 'threads', type: 'INT', value: 8 }]);
    expect(roomTab.comments?.map(comment => comment.content)).toEqual(['check adapter content before the run']);
    await guest.page.getByRole('tab', { name: /My analysis/ }).click();
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(2);

    // Someone with an invitation the host never made: nothing on their screen changes.
    const stranger = await person(browser, baseURL, [mine]);
    await open(stranger.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=not-an-invitation`);
    await signIn(stranger.page, 'Mallory');
    await expect(stranger.page.getByText('Could not join collaboration').first()).toBeVisible();
    await expect(stranger.page.getByRole('tab')).toHaveText([/My analysis/]);
    await expect(stranger.page.locator('.react-flow__node')).toHaveCount(2);
    expect((await storedTabs(stranger.page)).map(tab => tab.id)).toEqual(['e2e-guest-own']);

    await stranger.context.close();
    await guest.context.close();
    await stopSession(host.page);
    await host.context.close();
  });

  test('an edit made while the connection is down survives a look at another tab and reaches the room', async ({ browser, baseURL }) => {
    const host = await person(browser, baseURL, [
      hostWorkflow('e2e-host-offline'), workflow('e2e-host-other', 'Other work', [text('string_primitive_other_1', 150, 'something else')]),
    ]);
    // The host's collaboration socket goes through a switch that takes the connection away.
    const line = { down: false, open: new Set<{ ws: WebSocketRoute; server: WebSocketRoute }>() };
    await host.page.routeWebSocket(/\/ws\/collab\//, ws => {
      if (line.down) {
        void ws.close({ code: 3001, reason: 'offline' });
        return;
      }
      const entry = { ws, server: ws.connectToServer() };
      line.open.add(entry);
      ws.onClose(() => { line.open.delete(entry); void entry.server.close(); });
    });
    await open(host.page, '/');
    const room = await createLink(host.page, 'Ada Host');
    const guest = await person(browser, baseURL, []);
    await open(guest.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=${encodeURIComponent(room.invite_token)}`);
    await signIn(guest.page, 'Grace Guest');
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(1);
    await expect(host.page.locator('.collab-badge')).toContainText('2');

    line.down = true;
    for (const entry of [...line.open]) {
      void entry.ws.close({ code: 3001, reason: 'offline' });
      void entry.server.close();
    }
    await expect(host.page.locator('.collab-badge')).not.toContainText('Live');
    await addNode(host.page, 'sleep');
    await expect(host.page.locator('.react-flow__node')).toHaveCount(2);

    await host.page.getByRole('tab', { name: /Other work/ }).click();
    await expect(host.page.locator('.react-flow__node')).toHaveCount(1);
    // The room goes on without the host meanwhile.
    await addNode(guest.page, 'debug');
    await host.page.getByRole('tab', { name: /Trim and QC/ }).click();
    await expect(host.page.locator('.react-flow__node')).toHaveCount(2);
    // The guest has not got the host's edit: it exists in the host's editor only.
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(2);

    line.down = false;
    await expect(host.page.locator('.collab-badge')).toContainText('Live', { timeout: 60_000 });
    // Both edits on both sides: the host's own from while it was away, and the guest's.
    await expect(host.page.locator('.react-flow__node')).toHaveCount(3);
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(3);
    await expect(host.page.locator('.react-flow__node[data-id^="sleep_"]')).toHaveCount(1);
    await expect(guest.page.locator('.react-flow__node[data-id^="sleep_"]')).toHaveCount(1);
    expect(Object.keys((await roomOf(host.page, 'e2e-host-offline')).nodes)).toHaveLength(3);

    await guest.context.close();
    await stopSession(host.page);
    await host.context.close();
  });

  /** A host with a guest in the room of its workflow, whose socket goes through a line the test holds. */
  async function hostWithGuest(browser: Browser, baseURL: string | undefined, id: string) {
    const host = await person(browser, baseURL, [hostWorkflow(id)]);
    const line = await roomLine(host.page);
    await open(host.page, '/');
    const room = await createLink(host.page, 'Ada Host');
    const guest = await person(browser, baseURL, []);
    await open(guest.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=${encodeURIComponent(room.invite_token)}`);
    await signIn(guest.page, 'Grace Guest');
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(1);
    await expect(host.page.locator('.collab-badge')).toContainText('2');
    return { host, guest, line };
  }

  test('an edit made on a line that died unnoticed is not dropped at the next session: the host is asked', async ({ browser, baseURL }) => {
    const { host, guest, line } = await hostWithGuest(browser, baseURL, 'e2e-host-silent');
    line.fallSilent();
    await addNode(host.page, 'sleep');
    // Longer than an edit takes to be confirmed, and well before the socket is given up (30 s).
    await host.page.waitForTimeout(1500);
    await expect(host.page.locator('.collab-badge')).toContainText('Live');
    await expect.poll(async () => (await storedTabs(host.page))[0]?.nodes.length).toBe(2);
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(1);

    await reloadAndCreateLink(host.page);
    await expect(question(host.page)).toBeVisible();
    // The dialog with the link is not in its way, also once its code has had time to come.
    await host.page.waitForTimeout(1000);
    await expect(host.page.getByRole('dialog')).toHaveCount(1);
    await expect(host.page.locator('.react-flow__node')).toHaveCount(2);
    await expect(host.page.locator('.react-flow__node[data-id^="sleep_"]')).toHaveCount(1);
    expect(Object.keys((await roomOf(host.page, 'e2e-host-silent')).nodes)).toHaveLength(1);

    // "Keep mine" takes the edit to the room.
    await question(host.page).getByRole('button', { name: 'Keep mine' }).click();
    await closeShareDialog(host.page);
    await expect(guest.page.locator('.react-flow__node[data-id^="sleep_"]')).toHaveCount(1);

    await guest.context.close();
    await stopSession(host.page);
    await host.context.close();
  });

  test('an edit the room has confirmed counts as shared: the next session takes what a guest added since, without a question', async ({ browser, baseURL }) => {
    const { host, guest, line } = await hostWithGuest(browser, baseURL, 'e2e-host-confirmed');
    await addNode(host.page, 'sleep');
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(2);
    await expect.poll(() => line.editConfirmed()).toBe(true);
    await expect.poll(async () => (await storedTabs(host.page))[0]?.nodes.length).toBe(2);

    await reloadAndCreateLink(host.page, () => addNode(guest.page, 'debug'));
    await closeShareDialog(host.page);
    await expect(host.page.locator('.react-flow__node')).toHaveCount(3);
    await expect(host.page.locator('.react-flow__node[data-id^="sleep_"]')).toHaveCount(1);
    await expect(host.page.locator('.collab-badge')).toContainText('2');
    await expect(question(host.page)).toHaveCount(0);

    await guest.context.close();
    await stopSession(host.page);
    await host.context.close();
  });

  test('a host who shares again alone is asked before what a guest added is replaced, and not when nobody added anything', async ({ browser, baseURL }) => {
    const { host, guest, line } = await hostWithGuest(browser, baseURL, 'e2e-host-alone');
    await addNode(host.page, 'sleep');
    await expect(guest.page.locator('.react-flow__node')).toHaveCount(2);
    await expect.poll(() => line.editConfirmed()).toBe(true);
    await expect.poll(async () => (await storedTabs(host.page))[0]?.nodes.length).toBe(2);

    // The guest adds a node and leaves; the host edits the tab outside the session.
    await reloadAndCreateLink(host.page, async () => {
      await addNode(guest.page, 'debug');
      await expect.poll(async () => Object.keys((await roomOf(guest.page, 'e2e-host-alone')).nodes)).toHaveLength(3);
      await guest.context.close();
      await addNode(host.page, 'sleep');
    });
    await expect(question(host.page)).toBeVisible();
    expect(Object.keys((await roomOf(host.page, 'e2e-host-alone')).nodes).some(id => id.startsWith('debug'))).toBe(true);
    await question(host.page).getByRole('button', { name: "Use the session's version" }).click();
    await closeShareDialog(host.page);
    await expect(host.page.getByRole('tab')).toHaveText([/^Trim and QC/, /Trim and QC \(my copy\)/]);
    await expect(host.page.locator('.react-flow__node[data-id^="debug_"]')).toHaveCount(1);
    await stopSession(host.page);

    // Nobody was in the room since: the host's next edit goes into it.
    await addNode(host.page, 'sleep');
    await host.page.locator('.collab-badge').click();
    await host.page.getByRole('menuitem', { name: 'Create collaboration link' }).click();
    await closeShareDialog(host.page);
    await expect(host.page.locator('.collab-badge')).toContainText('Live');
    await expect.poll(async () => Object.keys((await roomOf(host.page, 'e2e-host-alone')).nodes)).toHaveLength(4);
    await expect(question(host.page)).toHaveCount(0);

    await stopSession(host.page);
    await host.context.close();
  });

  for (const [where, onSharedTab] of [['on the shared tab', true], ['on a tab of their own', false]] as const) {
    test(`a guest who is made a viewer while they are ${where} can only view from then on, and is told so${onSharedTab ? ', until the host says otherwise' : ''}`, async ({ browser, baseURL }) => {
      const id = `e2e-host-role-${onSharedTab ? 'here' : 'away'}`;
      const host = await person(browser, baseURL, [hostWorkflow(id)]);
      await open(host.page, '/');
      const room = await createLink(host.page, 'Ada Host');
      const guest = await person(browser, baseURL, [workflow('e2e-guest-role', 'My analysis', [text('string_primitive_own_1', 100, 'mine')])]);
      await open(guest.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=${encodeURIComponent(room.invite_token)}`);
      await signIn(guest.page, 'Grace Guest');
      const badge = guest.page.locator('.collab-badge');
      const nodes = guest.page.locator('.react-flow__node');
      await expect(badge).toContainText('Live');
      await expect(nodes).toHaveCount(1);
      await expect(guest.page.getByRole('tab', { name: /Trim and QC/ })).toHaveAttribute('aria-selected', 'true');
      // As an editor their node reaches the host.
      await addNode(guest.page, 'debug');
      await expect(host.page.locator('.react-flow__node')).toHaveCount(2);
      await guest.page.waitForTimeout(1000);

      const guestId = await personIn(host.page, id, 'Grace Guest');
      expect(guestId).not.toBeNull();
      const own = guest.page.getByRole('tab', { name: /My analysis/ });
      if (onSharedTab) {
        expect(await setRole(host.page, id, guestId!, 'viewer')).toBe(200);
      } else {
        // Out of the room by then: there is no socket to close.
        await own.click();
        await expect.poll(() => personIn(host.page, id, 'Grace Guest')).toBeNull();
        expect(await setRole(host.page, id, guestId!, 'viewer')).toBe(200);
        await expect(nodes).toHaveCount(1);
        await guest.page.getByRole('tab', { name: /Trim and QC/ }).click();
      }
      // On the shared tab they do nothing for it: the editor connects again by itself.
      await expect(guest.page.getByText('You can only view this workflow now').first()).toBeVisible();
      await expect(badge).toContainText('Live');
      await expect(nodes).toHaveCount(2);

      await addNode(guest.page, 'sleep');
      await guest.page.waitForTimeout(1500);
      await expect(host.page.locator('.react-flow__node')).toHaveCount(2);
      expect(Object.keys((await roomOf(host.page, id)).nodes)).toHaveLength(2);
      await addNode(host.page, 'debug');
      await expect(nodes).toHaveCount(4);

      if (onSharedTab) {
        // The old link does not make them an editor again.
        await open(guest.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=${encodeURIComponent(room.invite_token)}`);
        await expect(badge).toContainText('Live');
        await expect.poll(() => roleOf(host.page, id, guestId!)).toBe('viewer');
        // The host does, and they can edit without doing anything for it.
        expect(await setRole(host.page, id, guestId!, 'editor')).toBe(200);
        await expect(guest.page.getByText('You can edit this workflow now').first()).toBeVisible();
        await expect(badge).toContainText('Live');
        const held = Object.keys((await roomOf(host.page, id)).nodes).length;
        await addNode(guest.page, 'sleep');
        await expect.poll(async () => Object.keys((await roomOf(host.page, id)).nodes).length).toBe(held + 1);
      }

      await guest.context.close();
      await stopSession(host.page);
      await host.context.close();
    });
  }
});

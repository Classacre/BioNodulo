import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import type { RunSubmitted } from '../../contract/index';
import type { CloudConfig } from '../src/state/appAtoms';
import { toggleHistory } from './history';

// The MCP iframe uses the production host protocol. Only this in-memory
// fixture handles account/editor traffic; a direct browser API request fails.
const metadata = JSON.parse(readFileSync(new URL('../../bionodulo/nodes/node_metadata.json', import.meta.url), 'utf8'));
const catalog = Object.fromEntries(
  ['input_file', 'normalize_data', 'extract_columns', 'string_primitive', 'write_file']
    .map(id => [id, metadata[id]]),
);
const workflowId = '11111111-1111-4111-8111-111111111111';
const teamId = '22222222-2222-4222-8222-222222222222';
const userId = '33333333-3333-4333-8333-333333333333';
const account = { id: userId, name: 'Fixture researcher', email: 'researcher@example.org', team: { id: teamId, name: 'Research team' } };
type Json = Record<string, any>;
type CloudCall = { surface: string; path: string; method: string; body?: any; team_id?: string };
/** How the chat sizes the app's frame: with nothing named it grows to any height the app asks for. */
type ChatFrame = {
  /** The chat grows the frame up to this height and says so. */
  maxHeight?: number;
  /** The chat gives the frame this height, says so, and follows no size message. */
  height?: number;
  /** The chat takes no notice of size messages and says nothing about its height. */
  deaf?: boolean;
  /** After every size message the chat tells the app the frame's new height. */
  answersWithHeight?: boolean;
  theme?: 'light' | 'dark';
};
/** What was done to the workflow, newest first. */
const AUDIT = [
  { id: 'e5', at: '2026-10-01T09:30:00Z', action: 'run_submit', person: 'Fixture researcher', mine: true, app: 'ChatGPT', assistant: true, notes: [], changes: null, runId: 'r1' },
  { id: 'e4', at: '2026-10-01T09:20:00Z', action: 'update', person: 'Fixture researcher', mine: true, app: 'ChatGPT', assistant: true, notes: [], runId: null, changes: {
    added: [{ id: 'normalize', type: 'normalize_data' }, { id: 'gone', type: 'merge_tables', title: 'Put both tables together' }], removed: [],
    changed: [{ id: 'input', type: 'input_file', params: ['file', 'source'] }], linksAdded: 2, linksRemoved: 0, moved: 0 } },
  { id: 'e3', at: '2026-10-01T09:00:00Z', action: 'update', person: 'Fixture researcher', mine: true, app: 'ChatGPT', assistant: false, notes: [], runId: null, changes: {
    added: [], removed: [], changed: [], linksAdded: 0, linksRemoved: 0, moved: 2 } },
  { id: 'e2', at: '2026-09-30T15:00:00Z', action: 'update', person: 'Ada Lovelace', mine: false, app: null, assistant: true, notes: [], runId: null, changes: {
    added: [], removed: [], changed: [{ id: 'normalize', type: 'normalize_data', params: ['method'] }], linksAdded: 0, linksRemoved: 0, moved: 0 } },
  { id: 'e1', at: '2026-09-30T14:00:00Z', action: 'create', person: 'Ada Lovelace', mine: false, app: null, assistant: false, notes: [], changes: null, runId: null },
];

/** What a chat gives the frame before the app has asked for a height. */
const FIRST_FRAME = 150;

function initialRow() {
  return {
    id: workflowId, name: 'Counts workflow', description: '', updatedAt: '2026-10-01T00:00:01.000Z',
    definition: {
      version: '2.0', app: 'bionodulo', name: 'Counts workflow', description: '', groups: [], outputs: {},
      nodes: [
        { id: 'input', type: 'input_file', position: [20, 50], params: { file: 'uploads/team-fixture/id__counts.tsv', source: 'auto' } },
        { id: 'normalize', type: 'normalize_data', position: [350, 50], params: { method: 'cpm', log_transform: false } },
      ],
      edges: [{ id: 'e1', from: { node: 'input', output: 'file' }, to: { node: 'normalize', input: 'table' } }],
    },
  };
}

async function fixture(page: Page, options: { assetOrigin?: string; awaitReady?: boolean; allowForms?: boolean; initialRunId?: string; chat?: ChatFrame; emptyWorkflow?: boolean } = {}) {
  const calls: { name: string; args: Json }[] = [];
  const requests: CloudCall[] = [];
  const unknown: string[] = [];
  const browserApi: string[] = [];
  const browserSockets: string[] = [];
  const protocol: { method: string; params: Json }[] = [];
  let row = initialRow();
  if (options.emptyWorkflow) row.definition = { ...row.definition, nodes: [], edges: [] };
  const priorRows = new Map<string, ReturnType<typeof initialRow>>();
  let revision = 1;
  let rejectNextSave = false;
  let rejectNextSubmit = false;
  let runReads = 0;
  // The runs the conversation has started without the editor, newest first; `finish` ends them.
  const chatRuns: Json[] = [];
  let chatRunsEnded = false;
  const cloudFiles = [{ key: 'uploads/team-fixture/id__counts.tsv', name: 'counts.tsv', size: 42, updatedAt: '2026-10-01T00:00:00Z', url: 'https://outputs.example.org/counts.tsv' }];

  await page.context().addInitScript(() => {
    localStorage.setItem('bionodulo.language', 'en');
    localStorage.setItem('bionodulo.settings', '{}');
  });
  page.on('websocket', socket => browserSockets.push(socket.url()));
  await page.route(url => url.pathname.startsWith('/api/') || /clerk\./.test(url.hostname), route => {
    browserApi.push(route.request().url());
    return route.fulfill({ status: 599, body: 'Direct API traffic is forbidden inside MCP' });
  });
  await page.route('https://upload.example.org/**', route => route.fulfill({ status: 200, headers: { 'access-control-allow-origin': '*', 'access-control-allow-methods': 'PUT, OPTIONS', 'access-control-allow-headers': 'content-type' }, body: '' }));

  const json = (body: unknown, status = 200) => ({ status, body, content_type: 'application/json' });
  const envelope = (data: unknown, status = 200) => json({ success: status < 400, data }, status);
  const handle = (request: CloudCall) => {
    requests.push(request);
    const { surface, method } = request;
    const url = new URL(request.path, 'https://bionodulo.example');
    const path = url.pathname;
    const body = request.body ?? {};
    if (surface === 'editor') {
      if (method === 'GET' && path === '/api/config') return json({ editorMode: true, user: account, team: account.team, accountUrl: null, clerkPublishableKey: null, oauth: null } satisfies CloudConfig);
      if (method === 'GET' && path === '/api/object_info') return json(catalog);
      if (method === 'GET' && path === '/api/settings') return json({});
      if (method === 'GET' && path === '/api/registry/nodes') return json(catalog);
      if (method === 'POST' && path === '/api/manager/resolve') return json({ nodes: [], errors: [], warnings: [] });
      if (method === 'POST' && path === '/api/workflow/validate') return json({ valid: true, errors: [], warnings: [] });
      if (method === 'POST' && path === '/api/workflow/export') return json({ format: body.format, filename: 'workflow.json', content: JSON.stringify(body.workflow), portability: { supported: true } });
      if (method === 'POST' && path === '/api/workflow/import') return json({ workflow: row.definition, warnings: ['Review imported parameters.'] });
    }
    if (surface === 'website') {
      if (method === 'GET' && path === '/api/me') return envelope(account);
      if (method === 'GET' && path === '/api/workflows') return envelope([...priorRows.values(), row].map(item => ({ id: item.id, name: item.name, description: item.description, updatedAt: item.updatedAt })));
      if (method === 'GET' && path.endsWith('/audit')) {
        return envelope({ entries: url.searchParams.get('assistant') ? AUDIT.filter(entry => entry.assistant) : AUDIT, next: null });
      }
      if (method === 'GET' && path.endsWith('/pulse')) {
        const asked = path.split('/')[3] === row.id ? row : priorRows.get(path.split('/')[3]);
        if (asked) return envelope({ updatedAt: asked.updatedAt, lastRunAt: chatRuns[0]?.createdAt ?? null });
      }
      if (method === 'GET' && path.startsWith('/api/workflows/')) {
        const requestedId = path.slice('/api/workflows/'.length);
        if (requestedId === row.id) return envelope(row);
        if (priorRows.has(requestedId)) return envelope(priorRows.get(requestedId));
      }
      if (method === 'PUT' && path === `/api/workflows/${row.id}`) {
        if (rejectNextSave) { rejectNextSave = false; return json({ success: false, error: 'Workflow revision conflict' }, 409); }
        if (body.expectedUpdatedAt && body.expectedUpdatedAt !== row.updatedAt) return json({ success: false, error: 'Workflow revision conflict' }, 409);
        row = { ...row, name: body.name ?? row.name, description: body.description ?? row.description, definition: body.definition ?? row.definition, updatedAt: `2026-10-01T00:00:${String(++revision).padStart(2, '0')}.000Z` };
        return envelope(row);
      }
      if (method === 'POST' && path === '/api/workflows') {
        priorRows.set(row.id, row);
        row = { ...row, id: '44444444-4444-4444-8444-444444444444', name: body.name, definition: body.definition ?? row.definition, updatedAt: '2026-10-01T00:01:00.000Z' };
        return envelope(row, 201);
      }
      if (method === 'GET' && path === '/api/billing/credits') return json({ remaining: 194, monthlyCredits: 200, usedCredits: 6, plan: 'free' });
      if (method === 'POST' && path === '/api/billing/estimate') return json({ allowed: true, vcpu: 1, ramGb: 4, creditPerSecond: 0.00127, creditsPerHour: 4.572, caps: { maxVcpu: 4, maxRamGb: 16, allowsCustom: true } });
      if (method === 'GET' && path === '/api/files') return envelope(cloudFiles);
      if (method === 'POST' && path === '/api/files/verify') return envelope({ keys: (body.keys as string[]).filter(key => cloudFiles.some(file => file.key === key)) });
      if (method === 'POST' && path === '/api/files/presign') return envelope({ url: 'https://upload.example.org/staged.tsv', key: 'uploads/team-fixture/id__staged.tsv', method: 'PUT' });
      if (method === 'POST' && path === '/api/files/complete') {
        cloudFiles.push({ key: String(body.key), name: 'staged.tsv', size: 13, updatedAt: '2026-10-01T00:00:03Z', url: 'https://outputs.example.org/staged.tsv' });
        return envelope({ key: body.key });
      }
      if (method === 'GET' && path === '/api/runs' && url.search === '?view=summary') {
        return envelope(chatRuns.map(run => ({ ...run, status: chatRunsEnded ? 'completed' : 'running' })));
      }
      const chatRun = chatRuns.find(run => path.startsWith(`/api/runs/${run.id}`));
      if (method === 'GET' && chatRun) {
        const status = chatRunsEnded ? 'completed' : 'running';
        const step = (seq: number, type: string, node: string) => ({ seq, type, payload: { node_id: node }, createdAt: '2026-10-01T01:00:01Z' });
        const events = [step(1, 'node_start', 'input'), step(2, 'node_complete', 'input'), step(3, 'node_start', 'normalize'),
          ...(chatRunsEnded ? [step(4, 'node_complete', 'normalize')] : [])]
          .filter(event => event.seq > Number(url.searchParams.get('after_seq') ?? 0));
        if (path.endsWith('/events')) return envelope({ events, nextAfterSeq: events.at(-1)?.seq ?? Number(url.searchParams.get('after_seq') ?? 0), truncated: false });
        const result = (name: string, size: number) => ({ key: `${teamId}/${chatRun.id}/normalize/${name}`, name, size, url: `https://outputs.example.org/${name}` });
        const executed = JSON.stringify(row.definition);
        if (path.endsWith('/outputs')) {
          return envelope({ outputs: [result('result.tsv', 23), result('plot.png', PLOT.length * 0.75),
            { ...result('bionodulo-workflow.json', executed.length), key: `${teamId}/${chatRun.id}/ro-crate/workflow/bionodulo-workflow.json` }] });
        }
        if (path.endsWith('/outputs/start')) {
          if (url.searchParams.get('key')!.endsWith('.json')) return envelope({ kind: 'text', text: executed, cut: false, size: executed.length });
          return envelope(url.searchParams.get('key')!.endsWith('.png') ? { kind: 'image', type: 'image/png', base64: PLOT, size: PLOT.length * 0.75 }
            : { kind: 'text', text: 'gene\tcount\nTP53\t12\nMYC\t900\n', cut: false, size: 23 });
        }
        return json({ ...chatRun, status, logs: '', logsLength: 0, errorMessage: null, outputLocation: null, completedAt: chatRunsEnded ? '2026-10-01T01:00:09Z' : null,
          workflowContext: { schemaVersion: 1, workflowName: chatRun.workflowName, executionNodeIds: ['input', 'normalize'] } });
      }
      if (method === 'POST' && path === '/api/runs') {
        if (rejectNextSubmit) { rejectNextSubmit = false; return json({ success: false, error: 'Submission outcome unknown' }, 502); }
        return envelope({ runId: '55555555-5555-4555-8555-555555555555', status: 'queued' } satisfies RunSubmitted, 202);
      }
      if (method === 'GET' && path === '/api/runs/55555555-5555-4555-8555-555555555555') {
        runReads += 1;
        return json({ id: '55555555-5555-4555-8555-555555555555', status: runReads < 2 ? 'running' : 'completed', logs: 'INFO: Input completed\nINFO: Normalize completed', errorMessage: null, outputLocation: null, durationMs: 1000, creditsUsed: 0.01, createdAt: '2026-10-01T00:00:00Z', completedAt: runReads < 2 ? null : '2026-10-01T00:00:01Z' });
      }
      // A worker older than step events: the run is followed by its log text.
      if (method === 'GET' && path === '/api/runs/55555555-5555-4555-8555-555555555555/events') return envelope({ events: [], nextAfterSeq: 0, truncated: false });
      if (method === 'GET' && path === '/api/runs/55555555-5555-4555-8555-555555555555/outputs') return envelope({ outputs: [{ key: 'outputs/55555555-5555-4555-8555-555555555555/result.tsv', name: 'result.tsv', size: 23, url: 'https://outputs.example.org/result.tsv' }] });
    }
    unknown.push(`${surface} ${method} ${path}`);
    return json({ success: false, error: `Unmocked ${surface} route: ${method} ${path}` }, 404);
  };

  await page.exposeFunction('fixtureMcpTool', async (name: string, args: Json) => {
    calls.push({ name, args });
    if (name === 'get_account_info') return account;
    if (name === 'cloud_editor_request') return handle(args as CloudCall);
    // No get_workflow: the server's answers the definition with its secrets masked, and the editor must never take
    // that as the saved row. The editor reads rows through cloud_editor_request.
    throw new Error(`Unexpected MCP tool ${name}`);
  });
  await page.exposeFunction('fixtureTransport', (method: string, params: Json) => protocol.push({ method, params }));

  const index = await page.request.get('/');
  await page.context().grantPermissions(['local-network-access'], { origin: new URL(index.url()).origin });
  let resourceHtml = (await index.text()).replace('<html', '<html data-mcp-app="true"').replace('</head>', '<meta name="bionodulo-upload-origins" content="https://upload.example.org"></head>');
  if (options.assetOrigin) {
    // Match the production resource's HTML-only rewrite, without a <base> tag.
    resourceHtml = resourceHtml
      .replace(/((?:src|href)=")\/build\//g, `$1${options.assetOrigin}/build/`)
      .replace(/((?:src|href)=")\.\/assets\//g, `$1${options.assetOrigin}/build/assets/`);
  }
  await page.route('**/__mcp_resource', route => route.fulfill({ contentType: 'text/html', body: resourceHtml }));
  const chat = options.chat ?? {};
  await page.route('**/__mcp_host', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><body style="margin:0"><iframe title="BioNodulo MCP app" sandbox="allow-scripts allow-same-origin allow-downloads${options.allowForms ? ' allow-forms' : ''}" src="/__mcp_resource" style="display:block;border:0;width:100%;height:${chat.height ?? FIRST_FRAME}px"></iframe><script>
    // Like a chat: the frame starts small, grows to the height the app asks for (a limit or a fixed height
    // holds), fills the window in full size and is small again afterwards until the app asks anew.
    const frame = document.querySelector('iframe');
    const chat = ${JSON.stringify(chat)};
    const dimensions = chat.height ? {height:chat.height} : chat.maxHeight ? {maxHeight:chat.maxHeight} : undefined;
    const contextChanged = params => frame.contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params}, '*');
    let displayMode = 'inline';
    window.sizeMessages = [];
    window.contextChanged = contextChanged;
    window.show = mode => {
      displayMode = mode;
      frame.style.height = mode === 'fullscreen' ? '100vh' : (chat.height ?? ${FIRST_FRAME}) + 'px';
      contextChanged({displayMode:mode,...(dimensions ? {containerDimensions:mode === 'fullscreen' ? {height:innerHeight} : dimensions} : {})});
    };
    addEventListener('message', async event => {
      const message = event.data;
      if (!message || message.jsonrpc !== '2.0' || event.source !== frame.contentWindow) return;
      const reply = result => event.source.postMessage({jsonrpc:'2.0',id:message.id,result}, '*');
      if (message.method === 'ui/initialize') reply({protocolVersion:message.params.protocolVersion,hostInfo:{name:'Playwright MCP host',version:'1.0'},hostCapabilities:{serverTools:{},message:{text:{}},updateModelContext:{structuredContent:{}},openLinks:{}},hostContext:{theme:chat.theme ?? 'light',displayMode,availableDisplayModes:['inline','fullscreen'],...(dimensions ? {containerDimensions:dimensions} : {})}});
      else if (message.method === 'ui/notifications/initialized') event.source.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-result',params:{content:[],structuredContent:{workflow_id:'${workflowId}',team_id:'${teamId}',${options.initialRunId ? `run_id:'${options.initialRunId}',` : ''}capabilities:{}}}}, '*');
      else if (message.method === 'ui/notifications/size-changed') {
        window.sizeMessages.push(message.params);
        if (displayMode !== 'inline' || chat.height || chat.deaf || !message.params.height) return;
        const height = Math.min(message.params.height, chat.maxHeight ?? Infinity);
        frame.style.height = height + 'px';
        if (chat.answersWithHeight) contextChanged({containerDimensions:{height}});
      } else if (message.method === 'tools/call') {
        try { const value = await window.fixtureMcpTool(message.params.name, message.params.arguments); reply({content:[{type:'text',text:JSON.stringify(value)}],structuredContent:value}); }
        catch(error) { reply({isError:true,content:[{type:'text',text:error.message}]}); }
      } else if (message.id !== undefined) { await window.fixtureTransport(message.method, message.params); if (message.method === 'ui/request-display-mode') window.show(message.params.mode); reply(message.method === 'ui/request-display-mode' ? {mode:message.params.mode} : {}); }
    });
  </script></body></html>` }));
  await page.goto('/__mcp_host');
  const app = page.frameLocator('iframe');
  if (options.awaitReady !== false) {
    await expect(app.locator('.app-shell')).toBeVisible();
    await expect(app.locator('.workflow-tabs')).toContainText('Counts workflow');
    await expect(app.locator('.react-flow__node')).toHaveCount(row.definition.nodes.length);
  }
  return {
    app, calls, requests, unknown, browserApi, browserSockets, protocol, resourceHtml,
    row: () => row,
    externalEdit: (name: string) => { row = { ...row, name, updatedAt: `2026-10-01T00:00:${String(++revision).padStart(2, '0')}.000Z` }; },
    /** The conversation runs a saved workflow with the server's submit_run: no message of it reaches the editor. */
    runFromChat: (id: string, workflow: { id: string; name: string }) => {
      chatRuns.unshift({ id, workflowId: workflow.id, workflowName: workflow.name, createdAt: '2026-10-01T01:00:00Z', startedAt: '2026-10-01T01:00:00Z', durationMs: null, creditsUsed: null, mine: true });
    },
    finishRunsFromChat: () => { chatRunsEnded = true; },
    saveElsewhere: (id: string, name: string) => { priorRows.set(id, { ...initialRow(), id, name }); },
    conflictNextSave: () => { rejectNextSave = true; },
    failNextSubmission: () => { rejectNextSubmit = true; },
    frameHeight: () => page.locator('iframe').evaluate(frame => frame.getBoundingClientRect().height),
    sizeMessages: () => page.evaluate(() => (window as any).sizeMessages as { width?: number; height?: number }[]),
    show: (mode: 'inline' | 'fullscreen') => page.evaluate(value => (window as any).show(value), mode),
    contextChanged: (context: Json) => page.evaluate(value => (window as any).contextChanged(value), context),
  };
}

test('MCP loads the full App shell through the host bridge without direct APIs or sockets', async ({ page }, testInfo) => {
  const f = await fixture(page);
  await expect(f.app.locator('.topbar')).toBeVisible();
  await expect(f.app.locator('nav.left-rail')).toBeVisible();
  await expect(f.app.locator('.workflow-tabs')).toBeVisible();
  await f.app.locator('nav.left-rail').getByRole('button', { name: /^Console/ }).click();
  await expect(f.app.locator('.bottom-console')).toBeVisible();
  await expect(f.app.locator('.mcp-workbench')).toHaveCount(0);
  expect(f.calls[0]?.name).toBe('get_account_info');
  // The person comes from get_account_info: the host's verified account is not read again through /api/me.
  expect(f.requests.filter(r => r.path === '/api/me')).toEqual([]);
  expect(f.requests).toContainEqual(expect.objectContaining({ surface: 'editor', path: '/api/object_info', method: 'GET' }));
  expect(f.requests).toContainEqual(expect.objectContaining({ surface: 'website', path: '/api/workflows', method: 'GET' }));
  expect(f.browserApi).toEqual([]);
  expect(f.browserSockets).toEqual([]);
  expect(f.unknown).toEqual([]);
  await expect(f.app.locator('#bn-boot')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('desktop-full-app.png') });
});

test('the top bar names the credits once and keeps the runs under History in the run menu', async ({ page }) => {
  const f = await fixture(page);
  const bar = f.app.locator('.topbar');
  await expect(bar.getByText(/194 credits/)).toHaveCount(1);
  await expect(f.app.locator('.collab-badge')).toContainText('194 credits');
  await expect(bar.getByRole('button', { name: /^(Runs|History)/ })).toHaveCount(0);

  await f.app.locator('.run-split-toggle').click();
  const menu = f.app.getByRole('menu', { name: 'Run options' });
  // Rows the cloud editor hides leave no line at the menu's top.
  expect(await menu.evaluate(el => [...el.children].find(row => row.getClientRects().length)?.getAttribute('role'))).not.toBe('separator');
  await menu.getByRole('menuitem').last().click();
  await expect(f.app.getByRole('complementary', { name: 'History' })).toBeVisible();
});

test('full App remains usable in a narrow host panel', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 430, height: 844 });
  const f = await fixture(page);
  await expect(f.app.locator('.topbar')).toBeVisible();
  await expect(f.app.locator('.react-flow__node')).toHaveCount(2);
  await expect(f.app.locator('#bn-boot')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('narrow-full-app.png') });
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('canvas changes use cloud autosave and preserve the full library', async ({ page }) => {
  const f = await fixture(page);
  await f.app.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ }).click();
  await f.app.getByRole('combobox', { name: 'Search nodes' }).fill('normalize');
  await expect(f.app.locator('.rail-panel-body')).toContainText(/normalize/i);
  await f.app.locator('.workflow-tabs .wf-tab.active').dblclick();
  const name = f.app.locator('.workflow-tabs .wf-tab.active input');
  await name.fill('Reviewed counts workflow');
  await name.press('Enter');
  await expect.poll(() => f.requests.filter(r => r.surface === 'website' && r.method === 'PUT' && r.path === `/api/workflows/${workflowId}`).length, { timeout: 12_000 }).toBeGreaterThan(0);
  const save = f.requests.find(r => r.surface === 'website' && r.method === 'PUT' && r.path === `/api/workflows/${workflowId}`)!;
  expect(save.body).toMatchObject({ expectedUpdatedAt: '2026-10-01T00:00:01.000Z', expectedUserId: userId, expectedTeamId: teamId });
  expect(f.row().name).toBe('Reviewed counts workflow');
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('remote revision conflict preserves the other editor\'s saved workflow', async ({ page }) => {
  const f = await fixture(page);
  const pulses = () => f.requests.filter(request => request.path === `/api/workflows/${workflowId}/pulse`).length;
  await expect.poll(pulses).toBeGreaterThan(0);
  await f.app.locator('.workflow-tabs .wf-tab.active').dblclick();
  const name = f.app.locator('.workflow-tabs .wf-tab.active input');
  await name.fill('My conflicting edit');
  // Saved while the name is being typed, and the editor hears of it: it waits with the newer version.
  f.externalEdit('Remote collaborator version');
  const before = pulses();
  await expect.poll(pulses, { timeout: 13_000 }).toBeGreaterThan(before);
  await page.waitForTimeout(1_500);
  await name.press('Enter');
  // Both stay: the person is asked, and nothing is saved over the other one in the meantime.
  await f.app.locator('.island-pill').click();
  await expect(f.app.getByRole('button', { name: 'Load latest' })).toBeVisible({ timeout: 13_000 });
  await expect(f.app.getByRole('button', { name: 'Save mine as a copy' })).toBeVisible();
  await expect(f.app.locator('.workflow-tabs')).toContainText('My conflicting edit');
  await page.waitForTimeout(3_000);
  expect(f.row().name).toBe('Remote collaborator version');
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('a clean tab adopts a newer host workflow revision', async ({ page }) => {
  const f = await fixture(page);
  f.externalEdit('Host revised counts');
  await expect(f.app.locator('.workflow-tabs')).toContainText('Host revised counts', { timeout: 13_000 });
  expect(f.requests.filter(request => request.method === 'PUT' && request.path === `/api/workflows/${workflowId}`)).toEqual([]);
  expect(f.calls.map(call => call.name)).not.toContain('get_workflow');
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('a dirty tab offers Load latest after host revision changes', async ({ page }) => {
  const f = await fixture(page);
  const rowReads = () => f.requests.filter(request => request.method === 'GET' && request.path === `/api/workflows/${workflowId}`).length;
  const initialReads = rowReads();
  await f.app.locator('.workflow-tabs .wf-tab.active').dblclick();
  const name = f.app.locator('.workflow-tabs .wf-tab.active input');
  await name.fill('Local draft');
  await name.press('Enter');
  f.externalEdit('Remote saved version');
  await expect.poll(rowReads, { timeout: 13_000 }).toBeGreaterThan(initialReads);
  await expect(f.app.locator('.workflow-tabs')).toContainText('Local draft');
  await f.app.locator('.island-pill').click();
  await expect(f.app.getByRole('button', { name: 'Load latest' })).toBeVisible({ timeout: 13_000 });
  expect(f.row().name).toBe('Remote saved version');
  await f.app.getByRole('button', { name: 'Load latest' }).click();
  await expect(f.app.locator('.workflow-tabs')).toContainText('Remote saved version');
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('full App export and structural import use the cloud editor adapter', async ({ page }) => {
  const f = await fixture(page);
  await f.app.getByRole('button', { name: /Export workflow/ }).click();
  const exportDialog = f.app.getByRole('dialog', { name: 'Export workflow' });
  // A format is converted as soon as its tab is chosen.
  await exportDialog.getByRole('tab', { name: 'Snakemake', exact: true }).click();
  await expect.poll(() => f.requests.filter(r => r.surface === 'editor' && r.path === '/api/workflow/export').length).toBe(1);
  await expect(exportDialog.getByRole('textbox')).not.toBeEmpty();
  await exportDialog.getByRole('button', { name: 'Close' }).click();
  await f.app.locator('body').press('Control+i');
  const importDialog = f.app.getByRole('dialog', { name: 'Import workflow' });
  await importDialog.getByRole('button', { name: 'Snakemake', exact: true }).click();
  await importDialog.getByRole('textbox', { name: 'Workflow source' }).fill('rule all:\n  input: "counts.tsv"');
  await importDialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect.poll(() => f.requests.filter(r => r.surface === 'editor' && r.path === '/api/workflow/import').length).toBe(1);
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('the chat is the assistant, so the editor inside it offers none', async ({ page }) => {
  const f = await fixture(page);
  await expect(f.app.getByRole('button', { name: /^Run/ }).first()).toBeVisible();
  await expect(f.app.getByRole('button', { name: /AI Assistant/ })).toHaveCount(0);
  await f.app.locator('.react-flow__pane').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('Control+Shift+A');
  await expect(f.app.locator('.ai-input-row')).toHaveCount(0);
  await page.keyboard.press('Control+k');
  const palette = f.app.getByRole('dialog', { name: 'Command palette' });
  await palette.locator('input').first().fill('audit log');
  await expect(palette.getByText('Audit log', { exact: true })).toBeVisible();
  await palette.locator('input').first().fill('AI assistant');
  await expect(palette.getByText(/AI assistant$/i)).toHaveCount(0);
  expect(f.requests.some(request => request.path.startsWith('/api/ai/'))).toBe(false);
  expect(f.unknown).toEqual([]);
});

for (const [width, theme] of [[1280, 'light'], [700, 'dark']] as const) {
  test(`the audit log tells what an AI did from what a person did, at ${width} pixels, ${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ colorScheme: theme });
    const f = await fixture(page, { chat: { theme, height: 860 } });
    await f.app.locator('.app-menu-button').click();
    await f.app.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'File', exact: true }).hover();
    await f.app.getByRole('menu', { name: 'File', exact: true }).getByRole('menuitem', { name: 'Audit log' }).click();
    const sheet = f.app.getByRole('dialog', { name: 'Audit log' });
    await expect(sheet.getByRole('listitem')).toHaveCount(5);
    await expect(sheet.getByRole('listitem').nth(1)).toContainText('AI: ChatGPT');
    await expect(sheet.getByRole('listitem').nth(1)).toContainText('Added Normalize Data and Put both tables together');
    await expect(sheet.getByRole('listitem').nth(2)).toContainText('in ChatGPT');
    await expect(sheet.getByRole('listitem').nth(2)).not.toContainText('AI:');
    // Nothing is cut off, and nothing reaches past the sheet.
    const overflow = await sheet.evaluate(element => [...element.querySelectorAll('*')].filter(child => child.getBoundingClientRect().right > element.getBoundingClientRect().right + 1).length);
    expect(overflow).toBe(0);
    await page.screenshot({ path: testInfo.outputPath(`audit-${width}-${theme}.png`) });
    await sheet.getByRole('button', { name: 'AI only' }).click();
    await expect(sheet.getByRole('listitem')).toHaveCount(3);
    await sheet.getByRole('button', { name: 'Normalize Data', exact: true }).first().click();
    await expect(sheet).toHaveCount(0);
    expect(f.unknown).toEqual([]);
  });
}

test('Workspace exposes team cloud files without local filesystem calls', async ({ page }) => {
  const f = await fixture(page);
  await f.app.locator('nav.left-rail').getByRole('button', { name: /^Files/ }).click();
  await expect(f.app.locator('.workspace-cloud')).toContainText('counts.tsv');
  await expect(f.app.locator('.workspace-tabs')).toHaveCount(0);
  expect(f.requests).toContainEqual(expect.objectContaining({ surface: 'website', path: '/api/files', method: 'GET' }));
  expect(f.requests.some(request => request.surface === 'editor' && request.path.startsWith('/api/workspace/'))).toBe(false);
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('Workspace uploads through host presign and finalization, then binds the verified key for drag', async ({ page }) => {
  const f = await fixture(page);
  await f.app.locator('nav.left-rail').getByRole('button', { name: /^Files/ }).click();
  await f.app.getByLabel('Choose cloud files').setInputFiles({ name: 'staged.tsv', mimeType: 'text/tab-separated-values', buffer: Buffer.from('gene\tcount\na\t1\n') });
  await expect(f.app.locator('.workspace-file-list')).toContainText('staged.tsv');
  expect(f.requests.filter(request => request.path === '/api/files/presign')).toEqual([expect.objectContaining({ surface: 'website', method: 'POST', body: { filename: 'staged.tsv', contentType: 'text/tab-separated-values', size: 15 }, team_id: teamId })]);
  expect(f.requests.filter(request => request.path === '/api/files/complete')).toEqual([expect.objectContaining({ surface: 'website', method: 'POST', body: { key: 'uploads/team-fixture/id__staged.tsv' }, team_id: teamId })]);
  const draggedKey = await page.frameLocator('iframe').locator('.workspace-file-row').filter({ hasText: 'staged.tsv' }).evaluate(element => {
    const transfer = new DataTransfer();
    element.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: transfer }));
    return transfer.getData('application/bionodulo-workspace-file');
  });
  expect(draggedKey).toBe('uploads/team-fixture/id__staged.tsv');
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('initial host run context resumes the saved run without a new submission', async ({ page }) => {
  const runId = '55555555-5555-4555-8555-555555555555';
  const f = await fixture(page, { initialRunId: runId });
  await expect.poll(() => f.requests.filter(request => request.path === `/api/runs/${runId}?logs=none`).length).toBeGreaterThan(0);
  // The host asked to see this run, so the Runs panel opens with it.
  await expect(f.app.getByRole('complementary', { name: 'History' })).toBeVisible();
  // This legacy run has no immutable name or tagged node observations. Today's
  // saved Counts workflow must not silently become its historical source.
  await expect(f.app.locator('.queue-run-name')).toHaveText('Cloud run 55555555...5555');
  await expect(f.app.locator('.queue-run-meta')).toContainText('No node events observed');
  await expect(f.app.locator('.bio-node[data-node-id="input"]')).not.toHaveAttribute('data-status', 'completed');
  await expect(f.app.getByRole('button', { name: 'Delete run from history', exact: true })).toHaveCount(0);
  await expect(f.app.getByRole('button', { name: 'Retry', exact: true })).toHaveCount(0);
  expect(f.requests.filter(request => request.path === '/api/runs' && request.method === 'POST')).toEqual([]);
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

/** A small plot, as the website sends one into a chat, where no bytes travel. */
const PLOT = readFileSync(new URL('../../templates/r_visualization_pipeline.png', import.meta.url)).toString('base64');
const CHAT_RUN = '66666666-6666-4666-8666-666666666666';

test('a run the conversation starts lights up the steps of the open workflow, and leaves its results there', async ({ page }, testInfo) => {
  const f = await fixture(page);
  const step = (id: string) => f.app.locator(`.bio-node[data-node-id="${id}"]`);
  await expect.poll(() => f.requests.filter(request => request.path === '/api/runs?view=summary').length).toBeGreaterThan(0);
  f.runFromChat(CHAT_RUN, f.row());

  await expect(step('normalize')).toHaveAttribute('data-status', 'running', { timeout: 20_000 });
  await expect(step('input')).toHaveAttribute('data-status', 'completed');
  await page.screenshot({ path: testInfo.outputPath('chat-run-going.png') });
  // The canvas shows it; no panel opens over it and nothing has to be pressed.
  await expect(f.app.getByRole('complementary', { name: 'History' })).toHaveCount(0);

  f.finishRunsFromChat();
  await expect(step('normalize')).toHaveAttribute('data-status', 'completed', { timeout: 20_000 });
  // Its picture stands on the step, then the rows of its table, both through the host.
  await expect(step('normalize').getByRole('img', { name: 'plot.png' })).toBeVisible();
  await expect.poll(() => step('normalize').locator('.bio-node-preview-img').evaluate(image => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  await f.show('fullscreen');
  // The run executed the workflow as it is open here, and the chat could read that.
  await expect(step('normalize').locator('.bio-node-preview')).not.toHaveAttribute('data-unchecked');
  // What is not compared with the open workflow yet is hidden for a moment.
  await page.waitForTimeout(1_200);
  await page.screenshot({ path: testInfo.outputPath('chat-run-done.png') });
  await step('normalize').getByRole('button', { name: 'Next result' }).click();
  await expect(step('normalize').getByRole('cell', { name: 'TP53' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('chat-run-table.png') });
  await step('normalize').getByRole('cell', { name: 'TP53' }).click();
  await expect(f.app.getByRole('dialog').getByRole('cell', { name: 'MYC' })).toBeVisible();
  await page.keyboard.press('Escape');
  expect(f.requests.filter(request => request.path === '/api/runs' && request.method === 'POST')).toEqual([]);
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('an empty canvas goes to the workflow the conversation runs', async ({ page }, testInfo) => {
  const f = await fixture(page, { emptyWorkflow: true });
  const other = '77777777-7777-4777-8777-777777777777';
  await expect.poll(() => f.requests.filter(request => request.path === '/api/runs?view=summary').length).toBeGreaterThan(0);
  f.saveElsewhere(other, 'Protein structures');
  f.runFromChat(CHAT_RUN, { id: other, name: 'Protein structures' });

  await expect(f.app.locator('.workflow-tabs')).toContainText('Protein structures', { timeout: 20_000 });
  await expect(f.app.locator('.bio-node[data-node-id="normalize"]')).toHaveAttribute('data-status', 'running', { timeout: 20_000 });
  await page.screenshot({ path: testInfo.outputPath('chat-run-empty-canvas.png') });
  expect(f.unknown).toEqual([]);
});

test('with another workflow open, a notice leads to the run the conversation started', async ({ page }, testInfo) => {
  const f = await fixture(page);
  const other = '77777777-7777-4777-8777-777777777777';
  await expect.poll(() => f.requests.filter(request => request.path === '/api/runs?view=summary').length).toBeGreaterThan(0);
  f.saveElsewhere(other, 'Protein structures');
  f.runFromChat(CHAT_RUN, { id: other, name: 'Protein structures' });

  await expect(f.app.getByText('A run of Protein structures was started')).toBeVisible({ timeout: 20_000 });
  await page.screenshot({ path: testInfo.outputPath('chat-run-notice.png') });
  await expect(f.app.locator('.workflow-tabs')).not.toContainText('Protein structures');
  await f.app.getByRole('button', { name: 'Show', exact: true }).click();
  await expect(f.app.locator('.workflow-tabs')).toContainText('Protein structures');
  await expect(f.app.locator('.bio-node[data-node-id="normalize"]')).toHaveAttribute('data-status', 'running', { timeout: 20_000 });
  expect(f.unknown).toEqual([]);
});

test('production MCP resource loads dynamic App canvas assets from the asset origin', async ({ page }, testInfo) => {
  const assetOrigin = 'http://127.0.0.1:5176';
  const hostOrigin = new URL(testInfo.project.use.baseURL!).origin;
  const hostAssets: string[] = [];
  const assetFailures: string[] = [];
  const loadedStyles: string[] = [];
  const isAsset = (url: URL) => /\/(?:build\/)?assets\//.test(url.pathname);
  page.on('request', request => { const url = new URL(request.url()); if (url.origin === hostOrigin && isAsset(url)) hostAssets.push(url.href); });
  page.on('requestfailed', request => { if (isAsset(new URL(request.url()))) assetFailures.push(request.url()); });
  page.on('response', response => { const url = new URL(response.url()); if (isAsset(url) && !response.ok()) assetFailures.push(`${url.href}: ${response.status()}`); if (isAsset(url) && url.pathname.endsWith('.css') && response.ok()) loadedStyles.push(url.href); });
  await page.route(url => url.origin === hostOrigin && isAsset(url), route => route.fulfill({ status: 404, body: 'MCP host has no app assets' }));
  const f = await fixture(page, { assetOrigin });
  expect(f.resourceHtml).not.toMatch(/<base\b/i);
  await expect(f.app.locator('.react-flow__edge')).toHaveCount(1);
  await expect(f.app.locator('.react-flow__pane')).toHaveCSS('position', 'absolute');
  // The editor's own font arrives from there as well, and the browser can read it.
  const faces = () => f.app.locator('html').evaluate(html => [...html.ownerDocument.fonts]
    .map(face => `${face.family.replace(/["']/g, '')} ${face.status}`));
  await expect.poll(faces).toContain('Inter loaded');
  expect((await faces()).filter(face => face.endsWith(' error'))).toEqual([]);
  expect(hostAssets).toEqual([]);
  expect(assetFailures).toEqual([]);
  expect(loadedStyles.some(url => new URL(url).origin === assetOrigin)).toBe(true);
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('run review requires explicit paid confirmation before submitting through MCP', async ({ page }) => {
  const f = await fixture(page);
  await f.app.locator('.topbar').getByRole('button', { name: /^Run workflow/ }).click();
  const confirmation = f.app.getByRole('dialog');
  await expect(confirmation).toContainText(/credit|compute|run/i);
  expect(f.requests.filter(r => r.path === '/api/runs' && r.method === 'POST')).toEqual([]);
  await confirmation.getByRole('button', { name: 'Confirm paid run' }).click();
  await expect.poll(() => f.requests.filter(r => r.path === '/api/runs' && r.method === 'POST').length).toBe(1);
  const submission = f.requests.find(r => r.path === '/api/runs' && r.method === 'POST')!;
  expect(submission.body).toMatchObject({
    workflowId, confirmCreditUse: true, expectedWorkflowUpdatedAt: f.row().updatedAt,
    inputs: { artifacts: { 'uploads/team-fixture/id__counts.tsv': { uploadKey: 'uploads/team-fixture/id__counts.tsv', kind: 'file' } } },
  });
  // The run's input is checked by key through the host, not looked for in the file listing.
  expect(f.requests.filter(r => r.path === '/api/files/verify')).toEqual([expect.objectContaining({ surface: 'website', method: 'POST', body: { keys: ['uploads/team-fixture/id__counts.tsv'] } })]);
  expect(f.requests.filter(r => r.path === '/api/files' && r.method === 'GET')).toEqual([]);
  await expect.poll(() => f.requests.filter(r => r.path.startsWith('/api/runs/55555555-5555-4555-8555-555555555555?logsFrom=')).length, { timeout: 16_000 }).toBeGreaterThanOrEqual(2);
  // Neither the Runs panel nor the console opens by itself on a run.
  await expect(f.app.locator('.bottom-console')).toHaveCount(0);
  await toggleHistory(f.app);
  const download = f.app.getByRole('button', { name: 'Download result.tsv' });
  await expect(download).toBeVisible();
  await download.click();
  await expect.poll(() => f.protocol.some(item => item.method === 'ui/open-link')).toBe(true);
  expect(f.requests.filter(r => r.path.endsWith('/outputs')).length).toBeGreaterThanOrEqual(2);
  await f.app.locator('.runs-drawer-header button').click();
  await f.app.locator('nav.left-rail').getByRole('button', { name: /^Console/ }).click();
  await f.app.locator('.bottom-console').getByRole('button', { name: 'Expand All' }).click();
  // A finished group is folded, as after a run on this computer.
  await f.app.locator('.bottom-console').getByRole('button', { name: /^queue/ }).click();
  await expect(f.app.locator('.bottom-console')).toContainText('Run finished (completed)');
  expect(f.browserApi).toEqual([]);
  expect(f.unknown).toEqual([]);
});

test('MCP host fixture rejects an unknown cloud route with explicit 404', async ({ page }) => {
  const f = await fixture(page);
  const response = await page.evaluate(async () => (window as any).fixtureMcpTool('cloud_editor_request', { surface: 'editor', method: 'GET', path: '/api/not-real' }));
  expect(response).toMatchObject({ status: 404, body: { success: false } });
  expect(f.unknown).toContain('editor GET /api/not-real');
  expect(f.browserApi).toEqual([]);
});

test.describe('the height in a chat', () => {
  type Fixture = Awaited<ReturnType<typeof fixture>>;
  /** The app has settled: what it does by itself after opening has happened. */
  const settled = async (page: Page, f: Fixture) => {
    await expect(f.app.locator('#bn-boot')).toHaveCount(0);
    await page.waitForTimeout(1_000);
  };
  const shellHeight = (f: Fixture) => f.app.locator('.app-shell').evaluate(shell => shell.getBoundingClientRect().height);
  /** What lies on top at nine points of the canvas area and is not part of it. */
  const overCanvas = (f: Fixture) => f.app.locator('.main-canvas').evaluate(canvas => {
    const box = canvas.getBoundingClientRect();
    return [0.1, 0.5, 0.9].flatMap(x => [0.1, 0.5, 0.9].map(y =>
      canvas.ownerDocument.elementFromPoint(box.left + box.width * x, box.top + box.height * y)))
      .filter(top => !top || !canvas.contains(top)).map(top => top?.outerHTML.slice(0, 120) ?? 'nothing');
  });

  test('a chat that follows the size shows the workbench at a usable height after one message', async ({ page }, testInfo) => {
    const f = await fixture(page);
    await settled(page, f);
    await page.screenshot({ path: testInfo.outputPath('first-look.png') });
    expect(await f.frameHeight()).toBeGreaterThanOrEqual(600);
    expect(await shellHeight(f)).toBe(await f.frameHeight());
    expect(await f.sizeMessages()).toEqual([{ width: 1280, height: 640 }]);
  });

  test('the largest height a chat names is kept', async ({ page }) => {
    const f = await fixture(page, { chat: { maxHeight: 480 } });
    await settled(page, f);
    expect(await f.sizeMessages()).toEqual([{ width: 1280, height: 480 }]);
    expect(await f.frameHeight()).toBe(480);
    expect(await shellHeight(f)).toBe(480);
    // The person makes the chat's window larger: the app asks once for what it can use now.
    await f.contextChanged({ containerDimensions: { maxHeight: 900 } });
    await expect.poll(async () => (await f.sizeMessages()).map(size => size.height)).toEqual([480, 640]);
  });

  test('a fixed height is filled', async ({ page }) => {
    const f = await fixture(page, { chat: { height: 420 } });
    await settled(page, f);
    expect((await f.sizeMessages()).length).toBeLessThanOrEqual(1);
    expect(await f.frameHeight()).toBe(420);
    expect(await shellHeight(f)).toBe(420);
  });

  test('a chat that answers with the new height is not asked again', async ({ page }) => {
    const f = await fixture(page, { chat: { maxHeight: 500, answersWithHeight: true } });
    await settled(page, f);
    expect((await f.sizeMessages()).map(size => size.height)).toEqual([500]);
  });

  test('in a chat that takes no notice the page keeps its height and scrolls', async ({ page }) => {
    const f = await fixture(page, { chat: { deaf: true } });
    await settled(page, f);
    expect(await f.sizeMessages()).toHaveLength(1);
    expect(await f.frameHeight()).toBe(FIRST_FRAME);
    expect(await shellHeight(f)).toBe(640);
    const reached = await f.app.locator('html').evaluate(html => {
      html.scrollTop = 10_000;
      return { bottom: html.scrollTop + html.clientHeight, sideways: html.scrollWidth - html.clientWidth };
    });
    expect(reached).toEqual({ bottom: 640, sideways: 0 });
  });

  test('full size asks for nothing, and the way back asks again', async ({ page }) => {
    const f = await fixture(page);
    await settled(page, f);
    await f.app.locator('.topbar').getByRole('button', { name: 'Open full screen' }).click();
    await expect.poll(f.frameHeight).toBe(800);
    await expect.poll(() => shellHeight(f)).toBe(800);
    await page.waitForTimeout(500);
    expect(await f.sizeMessages()).toHaveLength(1);
    await f.show('inline');
    await expect.poll(f.frameHeight).toBe(640);
    await expect.poll(() => shellHeight(f)).toBe(640);
    await page.waitForTimeout(500);
    expect(await f.sizeMessages()).toHaveLength(2);
  });

  test('no window opens by itself, and Help still opens the welcome window', async ({ page }) => {
    const f = await fixture(page);
    await settled(page, f);
    await expect(f.app.getByRole('dialog')).toHaveCount(0);
    expect(await overCanvas(f)).toEqual([]);
    await f.app.locator('nav.left-rail').getByRole('button', { name: 'Help' }).click();
    await f.app.getByRole('menuitem', { name: /^Welcome/ }).click();
    await expect(f.app.getByRole('dialog', { name: 'Welcome to BioNodulo' })).toBeVisible();
  });

  test('an empty workflow shows its start card whole in a narrow chat', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 430, height: 900 });
    const f = await fixture(page, { emptyWorkflow: true });
    await settled(page, f);
    await page.screenshot({ path: testInfo.outputPath('empty-430.png') });
    await expect(f.app.getByRole('dialog')).toHaveCount(0);
    const card = f.app.locator('.empty-canvas-card');
    await expect(card).toBeInViewport({ ratio: 0.95 });
    expect(await card.evaluate(element => element.scrollHeight - element.clientHeight)).toBe(0);
    await expect(f.app.locator('.react-flow__controls')).toBeHidden();
  });

  for (const theme of ['light', 'dark'] as const) {
    for (const width of [430, 720, 1280]) {
      test(`everything can be reached at ${width} pixels, ${theme}`, async ({ page }, testInfo) => {
        await page.setViewportSize({ width, height: 900 });
        await page.emulateMedia({ colorScheme: theme });
        const f = await fixture(page, { chat: { theme } });
        await settled(page, f);
        const look = async (name: string) => {
          await expect(f.app.locator('html')).toHaveClass(theme === 'dark' ? /\bdark\b/ : /^(?!.*\bdark\b)/);
          await page.screenshot({ path: testInfo.outputPath(`${name}-${width}-${theme}.png`) });
          await expect(f.app.locator('.topbar').getByRole('button', { name: /^Run workflow/ })).toBeInViewport({ ratio: 0.95 });
          await expect(f.app.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ })).toBeInViewport({ ratio: 0.95 });
          expect(await overCanvas(f)).toEqual([]);
        };
        await look('inline');
        await f.app.locator('.topbar').getByRole('button', { name: 'Open full screen' }).click();
        await expect.poll(f.frameHeight).toBe(900);
        await page.waitForTimeout(500);
        await look('full');
        await f.show('inline');
        await expect.poll(f.frameHeight).toBe(640);
        await page.waitForTimeout(500);
        await look('back');
      });
    }
  }
});

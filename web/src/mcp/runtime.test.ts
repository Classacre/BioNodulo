import { afterEach, describe, expect, it, vi } from 'vitest';
import { McpCloudRuntime, type ConfirmPaidRun, type PaidRunReview } from './cloudRuntime';
import { paidRunQuestion } from './paidRunQuestion';
import { installMcpRuntime } from './runtime';
import type { WorkbenchHost, RecordValue } from './hostUtils';
import { apiGet } from '../api/client';
import { getCloudWorkflow } from '../api/website';
import { setLanguage } from '../i18n';

const row = { id: 'workflow', name: 'Cloud graph', description: null, definition: { nodes: [], edges: [] }, updatedAt: '2026-10-01T00:00:00Z' };
function fixture(review: ConfirmPaidRun = vi.fn(async () => true)) {
  const tool = vi.fn(async (name: string, args: RecordValue = {}) => {
    if (name === 'get_account_info') return { id: 'user', name: 'User', team: { id: String(args.team_id || 'team'), name: 'Team' } };
    if (name !== 'cloud_editor_request') throw new Error(`Unexpected tool ${name}`);
    const body = args.path === '/api/billing/credits' ? { remaining: 10 }
      : args.path === '/api/billing/estimate' ? { allowed: true, creditsPerHour: 5, vcpu: 1, ramGb: 4 }
      : args.path === '/api/runs' ? { success: true, data: { runId: 'run' } }
      : { success: true, data: row };
    return { status: 200, content_type: 'application/json', body };
  });
  const host = { connect: vi.fn(async () => {}), tool, onOpen: vi.fn(() => () => {}),
    context: vi.fn(async () => {}), openLink: vi.fn(async () => {}),
  } as unknown as WorkbenchHost;
  // The revision each open tab is based on, as the editor's document store holds it.
  const tabs = new Map<string, string>();
  const runtime = new McpCloudRuntime(host, review);
  runtime.readTabRevisions(id => tabs.get(id));
  return { tool, host, tabs, runtime };
}
const runBody = (extra: RecordValue = {}) => JSON.stringify({ workflowId: 'workflow', expectedWorkflowUpdatedAt: row.updatedAt, ...extra });
afterEach(() => { installMcpRuntime(undefined); vi.unstubAllGlobals(); });
describe('Full cloud app MCP transport', () => {
  it('boots as the cloud editor with verified identity and no Clerk credentials', async () => {
    const { runtime, tool } = fixture();
    const config = await runtime.connect();
    expect(config).toEqual({ editorMode: true, user: { id: 'user', name: 'User', email: '' }, team: { id: 'team', name: 'Team' },
      accountUrl: 'https://bionodulo.com', clerkPublishableKey: null, oauth: null });
    expect(tool.mock.calls.map(([name]) => name)).toEqual(['get_account_info']);
    const before = tool.mock.calls.length;
    expect(await (await runtime.request('editor', '/api/config')).json()).toEqual(config);
    expect(tool).toHaveBeenCalledTimes(before);
  });
  it('keeps the Clerk ids the verified account carries, and leaves out empty ones', async () => {
    const { runtime, tool } = fixture();
    tool.mockImplementationOnce(async () => ({
      id: 'user', clerkUserId: 'user_clerk', name: 'User', team: { id: 'team', name: 'Team', clerkOrgId: 'org_1' },
    }));
    const config = await runtime.connect();
    expect(config.user).toEqual({ id: 'user', clerkUserId: 'user_clerk', name: 'User', email: '' });
    expect(config.team).toEqual({ id: 'team', name: 'Team', clerkOrgId: 'org_1' });

    tool.mockImplementationOnce(async () => ({
      id: 'user', clerkUserId: '', name: 'User', team: { id: 'team', name: 'Team', clerkOrgId: '' },
    }));
    const bare = await runtime.selectTeam('team');
    expect(bare.user?.clerkUserId).toBeUndefined();
    expect(bare.team?.clerkOrgId).toBeUndefined();
  });
  it('routes both existing API clients through the bridge, with no direct fetch', async () => {
    const { runtime, tool } = fixture();
    await runtime.connect(); installMcpRuntime(runtime);
    const directFetch = vi.fn(() => { throw new Error('Unexpected direct fetch'); }); vi.stubGlobal('fetch', directFetch);
    await apiGet('/object_info'); await getCloudWorkflow('workflow');
    expect(tool).toHaveBeenCalledWith('cloud_editor_request', expect.objectContaining({ surface: 'editor', path: '/api/object_info', method: 'GET', team_id: 'team' }));
    expect(tool).toHaveBeenCalledWith('cloud_editor_request', expect.objectContaining({ surface: 'website', path: '/api/workflows/workflow' }));
    expect(directFetch).not.toHaveBeenCalled();
  });
  it.each(['https://evil.test/api/me', '//evil.test/api/me', '/api/../me', '/api/%2e%2e/me', '/api/a%2fb', '/api/a\\b', '/api/me#fragment'])('rejects unsafe path %s before making a tool call', async path => {
    const { runtime, tool } = fixture();
    await expect(runtime.request('website', path)).rejects.toThrow(); expect(tool).not.toHaveBeenCalled();
  });
  it('refuses a write that names no revision, and sends the one a write names', async () => {
    const { runtime, tool } = fixture(); await runtime.connect();
    await expect(runtime.request('website', '/workflows/workflow', { method: 'PUT', body: JSON.stringify({ definition: row.definition }) }))
      .rejects.toThrow('revision');
    expect(tool.mock.calls.filter(([, args]) => args?.method === 'PUT')).toHaveLength(0);
    await runtime.request('website', '/workflows/workflow', { method: 'PUT', body: JSON.stringify({ definition: row.definition, expectedUpdatedAt: row.updatedAt }) });
    expect(tool).toHaveBeenLastCalledWith('cloud_editor_request', expect.objectContaining({ body: { definition: row.definition, expectedUpdatedAt: row.updatedAt } }));
  });
  it('refuses to review a paid run that names no revision', async () => {
    const review = vi.fn(async () => true);
    const { runtime, tool, tabs } = fixture(review); await runtime.connect(); tabs.set('workflow', row.updatedAt);
    await expect(runtime.request('website', '/runs', { method: 'POST', body: JSON.stringify({ workflowId: 'workflow' }) }))
      .rejects.toThrow('Save the workflow');
    expect(review).not.toHaveBeenCalled();
    expect(tool.mock.calls.filter(([, args]) => args?.path === '/api/runs')).toHaveLength(0);
  });
  it('requires explicit review, charges once and preserves the reviewed revision', async () => {
    const review = vi.fn(async () => true);
    const { runtime, tool, tabs } = fixture(review); await runtime.connect(); tabs.set('workflow', row.updatedAt);
    await runtime.request('website', '/runs', { method: 'POST', body: runBody({ compute: { vcpu: 1, ramGb: 4 } }) });
    expect(review).toHaveBeenCalledWith({ workflowId: 'workflow', teamId: 'team', remaining: 10, creditsPerHour: 5, vcpu: 1, ramGb: 4 });
    const submitted = tool.mock.calls.filter(([, args]) => args?.path === '/api/runs');
    expect(submitted).toHaveLength(1);
    expect(submitted[0][1]?.body).toMatchObject({ confirmCreditUse: true, expectedWorkflowUpdatedAt: row.updatedAt });
  });
  it('lets the review of a run the website refused (409) cover its one resubmission, and nothing else', async () => {
    const review = vi.fn(async () => true);
    const { runtime, tool, tabs } = fixture(review);
    await runtime.connect(); tabs.set('workflow', row.updatedAt);
    const answers = [409, 200, 409, 409];
    tool.mockImplementation(async (name: string, args: RecordValue = {}) => {
      if (name !== 'cloud_editor_request') throw new Error(`Unexpected tool ${name}`);
      if (args.path === '/api/runs') {
        const status = answers.shift()!;
        return { status, content_type: 'application/json', body: status === 200 ? { success: true, data: { runId: 'run' } } : { success: false } };
      }
      const body = args.path === '/api/billing/credits' ? { remaining: 10 } : { allowed: true, creditsPerHour: 5, vcpu: 1, ramGb: 4 };
      return { status: 200, content_type: 'application/json', body };
    });
    const submit = (compute = { vcpu: 1, ramGb: 4 }) => runtime.request('website', '/runs', {
      method: 'POST', body: runBody({ compute, expectedWorkflowUpdatedAt: tabs.get('workflow') }),
    });
    const sent = () => tool.mock.calls.filter(([, args]) => args?.path === '/api/runs').map(([, args]) => args?.body);

    expect((await submit()).status).toBe(409);
    // The editor re-reads the row, finds what was to run at a newer revision and submits once more.
    tabs.set('workflow', '2026-10-01T02:00:00Z');
    runtime.allowResubmission('workflow');
    expect((await submit()).status).toBe(200);
    expect(review).toHaveBeenCalledOnce();
    expect(sent()[1]).toMatchObject({ confirmCreditUse: true, expectedWorkflowUpdatedAt: '2026-10-01T02:00:00Z' });

    // A later press is a new attempt; so is a resubmission that asks for other compute.
    expect((await submit()).status).toBe(409);
    expect(review).toHaveBeenCalledTimes(2);
    runtime.allowResubmission('workflow');
    expect((await submit({ vcpu: 4, ramGb: 16 })).status).toBe(409);
    expect(review).toHaveBeenCalledTimes(3);
    expect(sent()).toHaveLength(4);
  });
  it('reviews a submission the editor did not mark as a resubmission, and a second resubmission', async () => {
    const review = vi.fn(async () => true);
    const { runtime, tool, tabs } = fixture(review);
    await runtime.connect(); tabs.set('workflow', row.updatedAt);
    tool.mockImplementation(async (name: string, args: RecordValue = {}) => {
      if (name !== 'cloud_editor_request') throw new Error(`Unexpected tool ${name}`);
      if (args.path === '/api/runs') return { status: 409, content_type: 'application/json', body: { success: false } };
      const body = args.path === '/api/billing/credits' ? { remaining: 10 } : { allowed: true, creditsPerHour: 5, vcpu: 1, ramGb: 4 };
      return { status: 200, content_type: 'application/json', body };
    });
    const submit = () => runtime.request('website', '/runs', { method: 'POST', body: runBody() });

    await submit();
    await submit();
    expect(review).toHaveBeenCalledTimes(2);
    runtime.allowResubmission('workflow');
    await submit();
    expect(review).toHaveBeenCalledTimes(2);
    runtime.allowResubmission('workflow');
    await submit();
    expect(review).toHaveBeenCalledTimes(3);
  });
  it('shows the machine that is charged in review, and the size asked for when it is smaller', async () => {
    const review = vi.fn(async (_review: PaidRunReview) => false);
    let estimate: RecordValue = { allowed: true, creditsPerHour: 22, vcpu: 4, ramGb: 32, gpuCount: null, requested: { vcpu: 2, ramGb: 17 } };
    const { runtime, tool } = fixture(review);
    await runtime.connect();
    tool.mockImplementation(async (_name: string, args: RecordValue = {}) => ({
      status: 200, content_type: 'application/json', body: args.path === '/api/billing/credits' ? { remaining: 1234 } : estimate as never,
    }));
    const ask = async () => {
      await expect(runtime.request('website', '/runs', { method: 'POST', body: runBody({ compute: { vcpu: 2, ramGb: 17 } }) })).rejects.toThrow('cancelled');
      return review.mock.lastCall![0];
    };
    const larger = await ask();
    expect(larger).toMatchObject({ vcpu: 4, ramGb: 32, creditsPerHour: 22, requested: { vcpu: 2, ramGb: 17 } });
    expect(paidRunQuestion(larger).message).toBe(
      'Run the saved workflow workflow on 4 vCPU / 32 GB for team team? '
      + 'You asked for 2 vCPU / 17 GB: the next machine is 4 vCPU / 32 GB, and the run is charged for that one. '
      + 'The rate is 22 BioNodulo credits per hour; 1,234 credits remain. '
      + 'You pay by the second from the moment your machine has started until it is switched off, also when you cancel. Looking for a machine is free. '
      + 'This authorizes one run attempt.');
    await setLanguage('es');
    expect(paidRunQuestion(larger).message).toContain('Pediste 2 vCPU / 17 GB: la máquina siguiente es 4 vCPU / 32 GB, y se cobra por esa.');
    expect(paidRunQuestion(larger).message).toContain('también si cancelas. Buscar una máquina es gratis. Esto autoriza un solo intento');
    await setLanguage('en');

    // The machine asked for, an older website and a GPU worker have nothing to add.
    for (const answer of [{ requested: { vcpu: 4, ramGb: 32 } }, { requested: undefined }, { gpuCount: 2 }]) {
      estimate = { ...estimate, requested: { vcpu: 2, ramGb: 17 }, ...answer };
      const same = await ask();
      expect(same).not.toHaveProperty('requested');
      expect(paidRunQuestion(same).message).not.toContain('You asked for');
    }
    expect(paidRunQuestion(await ask()).message).toContain('4 vCPU / 32 GB with 2 A10 GPU(s)');
  });

  it('forwards GPU compute to the cost estimate and shows the GPU count in review', async () => {
    const review = vi.fn(async () => true);
    const { runtime, tool, tabs } = fixture(review);
    await runtime.connect(); tabs.set('workflow', row.updatedAt);
    tool.mockImplementation(async (name: string, args: RecordValue = {}) => {
      if (name !== 'cloud_editor_request') throw new Error(`Unexpected tool ${name}`);
      const body = args.path === '/api/billing/credits' ? { remaining: 10 }
        : args.path === '/api/billing/estimate' ? { allowed: true, creditsPerHour: 12, vcpu: 8, ramGb: 64, gpuCount: 1 }
        : { success: true, data: { runId: 'gpu-run' } };
      return { status: 200, content_type: 'application/json', body };
    });
    await runtime.request('website', '/runs', { method: 'POST', body: runBody({
      resourceProfile: 'gpu', compute: { vcpu: 8, ramGb: 64, gpuCount: 1 },
      customVcpu: 8, customMemoryGb: 64, gpuCount: 1,
    }) });
    expect(tool).toHaveBeenCalledWith('cloud_editor_request', expect.objectContaining({
      path: '/api/billing/estimate', body: expect.objectContaining({ gpuCount: 1, customVcpu: 8, customMemoryGb: 64 }),
    }));
    expect(review).toHaveBeenCalledWith(expect.objectContaining({ gpuCount: 1, vcpu: 8, ramGb: 64, creditsPerHour: 12 }));
    expect(tool).toHaveBeenCalledWith('cloud_editor_request', expect.objectContaining({
      path: '/api/runs', body: expect.objectContaining({ gpuCount: 1, confirmCreditUse: true }),
    }));
  });
  it('sends a paid run only while the editor lends it the revisions of its tabs', async () => {
    const review = vi.fn(async () => true);
    const { runtime, tool, tabs } = fixture(review); await runtime.connect(); tabs.set('workflow', row.updatedAt);
    const stopReading = runtime.readTabRevisions(id => tabs.get(id));
    stopReading();
    await expect(runtime.request('website', '/runs', { method: 'POST', body: runBody() })).rejects.toThrow('changed during review');
    expect(tool.mock.calls.filter(([, args]) => args?.path === '/api/runs')).toHaveLength(0);
  });
  it('does not submit after cancellation, a changed revision or an aborted review', async () => {
    for (const scenario of ['cancel', 'revision', 'abort']) {
      const abort = new AbortController();
      let tabs: Map<string, string>;
      const current = fixture(async () => {
        if (scenario === 'revision') tabs.set('workflow', 'new');
        if (scenario === 'abort') abort.abort();
        return scenario !== 'cancel';
      }); tabs = current.tabs;
      const runtime: McpCloudRuntime = current.runtime;
      await runtime.connect(); tabs.set('workflow', row.updatedAt);
      await expect(runtime.request('website', '/runs', { method: 'POST', body: runBody(), signal: abort.signal })).rejects.toThrow();
      expect(current.tool.mock.calls.filter(([, args]) => args?.path === '/api/runs')).toHaveLength(0);
    }
  });
  it('rejects team switches during review and concurrent run submissions', async () => {
    let release!: (value: boolean) => void;
    const { runtime, tool, tabs } = fixture(() => new Promise(resolve => { release = resolve; }));
    await runtime.connect(); tabs.set('workflow', row.updatedAt);
    const pending = runtime.request('website', '/runs', { method: 'POST', body: runBody() });
    await vi.waitFor(() => expect(release).toBeDefined());
    await expect(runtime.selectTeam('another')).rejects.toThrow('switching teams');
    await expect(runtime.request('website', '/runs', { method: 'POST', body: '{}' })).rejects.toThrow('already in progress');
    release(false); await expect(pending).rejects.toThrow('cancelled');
    expect(tool.mock.calls.filter(([, args]) => args?.path === '/api/runs')).toHaveLength(0);
  });
  it('refuses an answer that arrives after a team change', async () => {
    const { runtime, tool } = fixture(); await runtime.connect();
    let release!: (value: unknown) => void;
    tool.mockImplementationOnce(() => new Promise(resolve => { release = resolve; }) as never);
    const pending = runtime.request('website', '/workflows/workflow');
    await runtime.selectTeam('another');
    release({ status: 200, body: { success: true, data: row }, content_type: 'application/json' });
    await expect(pending).rejects.toThrow('destination changed');
  });
});

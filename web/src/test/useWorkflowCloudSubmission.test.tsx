import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const websiteMocks = vi.hoisted(() => ({
  createCloudWorkflowRow: vi.fn(),
  getCloudWorkflow: vi.fn(),
  getCurrentUser: vi.fn(),
  listCloudWorkflows: vi.fn(),
  saveCloudWorkflow: vi.fn(),
  submitCloudRun: vi.fn(),
}));

const loggingMocks = vi.hoisted(() => ({ logError: vi.fn() }));

vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...websiteMocks,
}));
vi.mock('../state/logging', () => loggingMocks);

import { useWorkflow } from '../hooks/workflow/useWorkflow';
import type { WorkflowRow } from '@bionodulo/contract';
import { CloudRunSubmissionError, rowToWorkflow, WebsiteApiError, workflowDefinition } from '../api/website';
import { cloudConfigAtom } from '../state/appAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';

// The desktop app signed in to a cloud account: local mode, website at accountUrl.
function desktopWrapper() {
  const store = createStore();
  store.set(cloudConfigAtom, {
    editorMode: false, user: null, team: null,
    accountUrl: 'https://cloud.example.test', clerkPublishableKey: null, oauth: null,
  });
  return ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
}

const workflow: Workflow = {
  id: 'wf-local-client-id',
  version: '2.0',
  app: 'bionodulo',
  name: 'Cloud canary',
  description: '',
  nodes: [],
  edges: [],
  outputs: {},
  parameters: [{ name: 'tiny_sam', type: 'SAM', required: true }],
};

type Account = { userId: string; teamId: string };
type Scope = { expectedUserId?: string; expectedTeamId?: string };
type StoredRow = WorkflowRow & { teamId: string };
const ACCOUNT_A: Account = { userId: 'user-a', teamId: 'team-a' };

/**
 * The website's workflow routes as far as Run on Cloud uses them: a POST that
 * replays a creation key, a PUT that refuses a stale revision (409) or a
 * missing or other team's row (404), refusal of a changed sign-in, and /me.
 * A run that names a revision is refused (409) unless the row is at it.
 */
function fakeWebsite() {
  let clock = Date.parse('2026-11-12T10:00:00.000Z');
  const tick = () => new Date(clock += 1000).toISOString();
  const rows = new Map<string, StoredRow>();
  const created = new Map<string, string>();
  let nextRow = 0;
  let account = ACCOUNT_A;
  const scopeChanged = (scope?: Scope) => (scope?.expectedUserId !== undefined && scope.expectedUserId !== account.userId)
    || (scope?.expectedTeamId !== undefined && scope.expectedTeamId !== account.teamId);
  const copy = ({ teamId: _teamId, ...row }: StoredRow): WorkflowRow => structuredClone(row);

  websiteMocks.getCurrentUser.mockImplementation(async () => ({
    id: account.userId, name: null, email: null, team: { id: account.teamId, name: account.teamId },
  }));
  websiteMocks.createCloudWorkflowRow.mockImplementation(async (
    name: string, options: Scope & { clientRequestId: string; workflow: Workflow },
  ) => {
    if (scopeChanged(options)) throw new WebsiteApiError('Your signed-in account or team changed.', 409);
    const key = `${account.teamId}:${options.clientRequestId}`;
    const existing = rows.get(created.get(key) ?? '');
    if (existing) return copy(existing);
    const now = tick();
    const row: StoredRow = { id: `cloud-${++nextRow}`, teamId: account.teamId, name, description: null,
      definition: workflowDefinition(options.workflow), createdAt: now, updatedAt: now };
    rows.set(row.id, row);
    created.set(key, row.id);
    return copy(row);
  });
  websiteMocks.saveCloudWorkflow.mockImplementation(async (wf: Workflow, context?: Scope & { expectedUpdatedAt?: string }) => {
    if (scopeChanged(context)) throw new WebsiteApiError('Your signed-in account or team changed.', 409);
    const row = rows.get(wf.id ?? '');
    if (!row || row.teamId !== account.teamId) throw new WebsiteApiError('Workflow not found', 404);
    if (context?.expectedUpdatedAt !== undefined && context.expectedUpdatedAt !== row.updatedAt) {
      throw new WebsiteApiError('Workflow changed since it was opened.', 409);
    }
    Object.assign(row, { name: wf.name, definition: workflowDefinition(wf), updatedAt: tick() });
    return copy(row);
  });
  websiteMocks.submitCloudRun.mockImplementation(async (
    id: string, _compute?: unknown, _inputs?: unknown, _parameters?: unknown, expectedRevision?: string,
  ) => {
    if (expectedRevision !== undefined && expectedRevision !== rows.get(id)?.updatedAt) {
      throw new CloudRunSubmissionError('Workflow changed after run review.', false, id, 409);
    }
    return { runId: `run-${id}` };
  });
  websiteMocks.listCloudWorkflows.mockImplementation(async () => [...rows.values()]
    .filter(row => row.teamId === account.teamId).map(({ id, name }) => ({ id, name, description: null })));
  websiteMocks.getCloudWorkflow.mockImplementation(async (id: string) => {
    const row = rows.get(id);
    if (!row || row.teamId !== account.teamId) throw new WebsiteApiError('Workflow not found', 404);
    return rowToWorkflow(copy(row));
  });

  return {
    rows,
    signIn(next: Account) { account = next; },
    /** A workflow that already exists in the signed-in team. */
    seed(id: string, wf: Workflow) {
      const now = tick();
      rows.set(id, { id, teamId: account.teamId, name: wf.name, description: null,
        definition: workflowDefinition(wf), createdAt: now, updatedAt: now });
    },
    /** Another editor stores the row again without changing it, as editors did on every Run. */
    resaveInCloud(id: string) {
      rows.get(id)!.updatedAt = tick();
    },
    /** A teammate saves another version of the row from the hosted editor. */
    saveInCloud(id: string, wf: Workflow) {
      Object.assign(rows.get(id)!, { name: wf.name, definition: workflowDefinition(wf), updatedAt: tick() });
    },
    /** A teammate edits and renames the row in the hosted editor. */
    editInCloud(id: string, name: string) {
      Object.assign(rows.get(id)!, { name, definition: { nodes: [{ id: 'cloud-node' }], edges: [] }, updatedAt: tick() });
    },
    /** The next creation commits on the server, but its response is lost. */
    loseNextCreateResponse() {
      const create = websiteMocks.createCloudWorkflowRow.getMockImplementation()!;
      websiteMocks.createCloudWorkflowRow.mockImplementationOnce(async (...args: Parameters<typeof create>) => {
        await create(...args);
        throw new Error('network down');
      });
    },
  };
}

const submittedRows = () => websiteMocks.submitCloudRun.mock.calls.map(call => call[0]);
const requestIds = () => websiteMocks.createCloudWorkflowRow.mock.calls.map(call => call[1].clientRequestId);

async function runOnCloud(result: { current: ReturnType<typeof useWorkflow> }, wf: Workflow = workflow) {
  await act(async () => { await result.current.submitRun(wf, { forceCloud: true }); });
}

describe('useWorkflow cloud submission', () => {
  let website: ReturnType<typeof fakeWebsite>;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    website = fakeWebsite();
  });

  it('creates the cloud row with its definition in one request, then submits canonical inputs', async () => {
    const { result } = renderHook(() => useWorkflow());
    const parameters = { tiny_sam: '/workspace/tiny.sam' };
    const inputs = {
      artifacts: {
        '/workspace/tiny.sam': {
          uploadKey: 'uploads/team-id/123e4567-e89b-12d3-a456-426614174000__tiny.sam',
          kind: 'file' as const,
        },
      },
    };

    await act(async () => {
      await result.current.submitRun(workflow, {
        forceCloud: true,
        parameters,
        inputs,
      });
    });

    expect(websiteMocks.createCloudWorkflowRow).toHaveBeenCalledWith('Cloud canary', {
      clientRequestId: expect.stringMatching(/^[0-9a-f-]{36}$/), workflow,
      expectedUserId: 'user-a', expectedTeamId: 'team-a',
    });
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    // The desktop has just written the row it runs, so the run names no revision.
    expect(websiteMocks.submitCloudRun).toHaveBeenCalledWith(
      'cloud-1',
      undefined,
      inputs,
      parameters,
      undefined,
      undefined,
    );
  });

  it('reuses one cloud row and names the revision it last wrote on every update', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    const edited = { ...workflow, name: 'Cloud canary v2' };

    await runOnCloud(result);
    const createdRevision = website.rows.get('cloud-1')!.updatedAt;
    await runOnCloud(result, edited);
    const savedRevision = website.rows.get('cloud-1')!.updatedAt;
    await runOnCloud(result, edited);

    expect(websiteMocks.createCloudWorkflowRow).toHaveBeenCalledTimes(1);
    expect(websiteMocks.saveCloudWorkflow).toHaveBeenNthCalledWith(1, { ...edited, id: 'cloud-1' }, {
      expectedUserId: 'user-a', expectedTeamId: 'team-a', expectedUpdatedAt: createdRevision,
    });
    expect(websiteMocks.saveCloudWorkflow.mock.calls[1][1].expectedUpdatedAt).toBe(savedRevision);
    expect(website.rows.get('cloud-1')!.name).toBe('Cloud canary v2');
    expect(submittedRows()).toEqual(['cloud-1', 'cloud-1', 'cloud-1']);
  });

  it('says of a sheet\'s row that it is one, when it creates the row, writes it and runs it', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    for (const name of ['S0', 'S1']) {
      await act(async () => { await result.current.submitRun({ ...workflow, name }, { forceCloud: true, sheetRow: true }); });
    }
    expect(websiteMocks.createCloudWorkflowRow.mock.calls[0][1]).toMatchObject({ audit: { sheet: true } });
    expect(websiteMocks.saveCloudWorkflow.mock.calls[0][1]).toMatchObject({ audit: { sheet: true } });
    expect(websiteMocks.submitCloudRun.mock.calls.map(call => call[5])).toEqual([true, true]);
  });

  it('creates a new row and leaves the cloud edit alone when the row changed in the cloud', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    await runOnCloud(result);
    website.editInCloud('cloud-1', 'Edited in the cloud');
    const cloudEdit = structuredClone(website.rows.get('cloud-1'));

    await runOnCloud(result, { ...workflow, name: 'Desktop edit' });
    await runOnCloud(result, { ...workflow, name: 'Desktop edit' });

    expect(website.rows.get('cloud-1')).toEqual(cloudEdit);
    expect(website.rows.get('cloud-2')!.name).toBe('Desktop edit');
    expect(new Set(requestIds()).size).toBe(2);
    expect(submittedRows()).toEqual(['cloud-1', 'cloud-2', 'cloud-2']);
  });

  it('creates a new row when the remembered cloud workflow no longer exists', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    await runOnCloud(result);
    website.rows.delete('cloud-1');

    await runOnCloud(result);
    await runOnCloud(result);

    expect(new Set(requestIds()).size).toBe(2);
    expect(submittedRows()).toEqual(['cloud-1', 'cloud-2', 'cloud-2']);
  });

  it('keeps separate rows per account and team on one desktop', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    await runOnCloud(result);
    website.signIn({ userId: 'user-b', teamId: 'team-a' });
    await runOnCloud(result, { ...workflow, name: 'Account B' });
    website.signIn({ userId: 'user-a', teamId: 'team-b' });
    await runOnCloud(result, { ...workflow, name: 'Team B' });
    website.signIn(ACCOUNT_A);
    await runOnCloud(result);
    website.signIn({ userId: 'user-a', teamId: 'team-b' });
    await runOnCloud(result, { ...workflow, name: 'Team B again' });

    expect(website.rows.get('cloud-1')!.name).toBe('Cloud canary');
    expect(website.rows.get('cloud-2')!.name).toBe('Account B');
    expect(website.rows.get('cloud-3')!.name).toBe('Team B again');
    expect(website.rows.size).toBe(3);
    expect(submittedRows()).toEqual(['cloud-1', 'cloud-2', 'cloud-3', 'cloud-1', 'cloud-3']);
  });

  it('gives two imports with the same converter id two cloud rows', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    const imported = (name: string): Workflow => ({ ...workflow, id: 'imported_nextflow', name, parameters: [] });
    act(() => { result.current.addWorkflow(imported('Pipeline 1')); });
    act(() => { result.current.addWorkflow(imported('Pipeline 2')); });
    const [first, second] = result.current.workflows.slice(-2);

    await runOnCloud(result, first);
    await runOnCloud(result, second);

    expect(first.id).not.toBe(second.id);
    expect(website.rows.get('cloud-1')!.name).toBe('Pipeline 1');
    expect(website.rows.get('cloud-2')!.name).toBe('Pipeline 2');
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
  });

  it('does not reuse a row remembered before revisions were checked', async () => {
    localStorage.setItem('bionodulo.cloud.runTargets', JSON.stringify({ [workflow.id!]: { cloudId: 'cloud-legacy' } }));
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });

    await runOnCloud(result);

    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(submittedRows()).toEqual(['cloud-1']);
    expect(localStorage.getItem('bionodulo.cloud.runTargets')).not.toContain('cloud-legacy');
  });

  it('replays the creation key after a lost response and saves the current definition', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    website.loseNextCreateResponse();
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('network down');

    await runOnCloud(result, { ...workflow, name: 'Edited after the lost response' });

    const [first, second] = requestIds();
    expect(second).toBe(first);
    expect(website.rows.size).toBe(1);
    expect(website.rows.get('cloud-1')!.name).toBe('Edited after the lost response');
    expect(submittedRows()).toEqual(['cloud-1']);
  });

  it('does not overwrite a replayed row that was edited in the cloud meanwhile', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    website.loseNextCreateResponse();
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('network down');
    website.editInCloud('cloud-1', 'Edited in the cloud');
    const cloudEdit = structuredClone(website.rows.get('cloud-1'));

    await runOnCloud(result);

    expect(website.rows.get('cloud-1')).toEqual(cloudEdit);
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(submittedRows()).toEqual(['cloud-2']);
  });

  it('says that the cloud copy was deleted while the run was on its way, and stores a new one for the next run', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    websiteMocks.submitCloudRun.mockImplementationOnce(async (id: string) => {
      website.rows.delete(id);
      throw new CloudRunSubmissionError('Not found', false, id, 404);
    });
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('The cloud copy of this workflow was deleted, so it did not run. Run on Cloud again to store a new copy and run it.');

    await runOnCloud(result);

    expect([...website.rows.keys()]).toEqual(['cloud-2']);
    expect(submittedRows().at(-1)).toBe('cloud-2');
  });

  it('does not submit when workflow persistence fails', async () => {
    const persistenceError = new Error('workflow persistence failed');
    websiteMocks.createCloudWorkflowRow.mockRejectedValueOnce(persistenceError);
    const { result } = renderHook(() => useWorkflow());

    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('workflow persistence failed');

    expect(loggingMocks.logError).toHaveBeenCalledWith('cloud.run.save', persistenceError);
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('writes and submits nothing while the signed-in account is unknown', async () => {
    websiteMocks.getCurrentUser.mockRejectedValueOnce(new WebsiteApiError('Unauthorized', 401));
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });

    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('Unauthorized');

    expect(websiteMocks.createCloudWorkflowRow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('does not submit when saving the remembered cloud row fails', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    await runOnCloud(result);
    const persistenceError = new WebsiteApiError('Workflow update rejected', 500);
    websiteMocks.saveCloudWorkflow.mockRejectedValueOnce(persistenceError);

    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('Workflow update rejected');

    expect(loggingMocks.logError).toHaveBeenCalledWith('cloud.run.save', persistenceError);
    expect(websiteMocks.createCloudWorkflowRow).toHaveBeenCalledTimes(1);
    expect(websiteMocks.submitCloudRun).toHaveBeenCalledTimes(1);
  });

  it('rejects cloud dry-run previews before reaching a local run endpoint', async () => {
    const { result } = renderHook(() => useWorkflow());
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true, dry_run: true });
    })).rejects.toThrow('Dry-run execution previews');
    expect(websiteMocks.createCloudWorkflowRow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('requires explicit provenance bindings for cloud upload keys', async () => {
    const { result } = renderHook(() => useWorkflow());
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true,
        parameters: { tiny_sam: 'uploads/team-id/verified__tiny.sam' },
      });
    })).rejects.toThrow('uploads/team-id/verified__tiny.sam');
    expect(websiteMocks.createCloudWorkflowRow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('submits exact bundled template inputs for the worker to resolve', async () => {
    const { result } = renderHook(() => useWorkflow());
    await act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true,
        parameters: { tiny_sam: 'templates/data/smoke/coding_sequences.fasta' },
      });
    });
    expect(websiteMocks.submitCloudRun).toHaveBeenCalled();
  });

  it.each([
    'templates/data/../../private.sam',
    'templates/data/not-a-curated-file.sam',
    'examples/data/not-a-curated-file.sam',
  ])('rejects an untrusted path even inside a template namespace: %s', async path => {
    const { result } = renderHook(() => useWorkflow());
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true, parameters: { tiny_sam: path } });
    })).rejects.toThrow('unstaged local input');
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('fails closed when selected-node execution is requested in the cloud', async () => {
    const { result } = renderHook(() => useWorkflow());

    await expect(act(async () => {
      await result.current.submitRun(workflow, {
        forceCloud: true,
        target_nodes: ['selected-node'],
      });
    })).rejects.toThrow('target_nodes');

    expect(websiteMocks.createCloudWorkflowRow).not.toHaveBeenCalled();
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('fails before persistence when a local runtime file has not been staged', async () => {
    const { result } = renderHook(() => useWorkflow());

    await expect(act(async () => {
      await result.current.submitRun(workflow, {
        forceCloud: true,
        parameters: { tiny_sam: '/workspace/unstaged.sam' },
      });
    })).rejects.toThrow('/workspace/unstaged.sam');

    expect(websiteMocks.createCloudWorkflowRow).not.toHaveBeenCalled();
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });
});

describe('a run in the cloud editor', () => {
  let website: ReturnType<typeof fakeWebsite>;
  const shared: Workflow = { ...workflow, id: 'wf', name: 'Shared workflow', parameters: [] };

  function cloudEditor() {
    const store = createStore();
    store.set(cloudConfigAtom, {
      editorMode: true,
      user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
      accountUrl: null, clerkPublishableKey: null, oauth: null,
    });
    const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
    return renderHook(() => useWorkflow(), { wrapper });
  }

  const submittedRevisions = () => websiteMocks.submitCloudRun.mock.calls.map(call => call[4]);
  const notice = () => getNotificationsSnapshot().find(notification => notification.id === 'cloud-save-wf');
  const run = (result: { current: ReturnType<typeof useWorkflow> }) => act(async () => {
    await result.current.submitRun(result.current.activeWorkflow);
  });

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    dismissAllNotifications();
    website = fakeWebsite();
    website.seed('wf', shared);
    writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
  });

  it('does not write a workflow that has no unsaved change, and names the revision the tab is at', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    const revision = website.rows.get('wf')!.updatedAt;

    await run(result);
    await run(result);
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(website.rows.get('wf')!.updatedAt).toBe(revision);
    expect(submittedRows()).toEqual(['wf', 'wf']);
    expect(submittedRevisions()).toEqual([revision, revision]);
    expect(result.current.cloudSaveStates).toEqual({});
    expect([...result.current.dirtyIds]).toEqual([]);
  });

  it('saves an edited workflow first and runs the revision that save produced', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    act(() => result.current.updateWorkflow(0, { name: 'Edited' }));
    await run(result);
    expect(websiteMocks.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(website.rows.get('wf')!.name).toBe('Edited');
    expect(submittedRevisions()).toEqual([website.rows.get('wf')!.updatedAt]);
  });

  it('runs a workflow that a teammate only stored again, without a conflict', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    const opened = website.rows.get('wf')!.updatedAt;
    website.resaveInCloud('wf');

    await run(result);
    expect(submittedRevisions()).toEqual([opened, website.rows.get('wf')!.updatedAt]);
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(result.current.cloudSaveStates).toEqual({});
    expect(notice()).toBeUndefined();
  });

  it('refuses to run a tab that no longer holds what its row holds, and offers the latest version', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    website.saveInCloud('wf', { ...shared, name: 'Theirs' });

    await expect(run(result)).rejects.toThrow('This workflow was changed elsewhere');
    expect(websiteMocks.submitCloudRun).toHaveBeenCalledTimes(1);
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    await waitFor(() => expect(notice()).toMatchObject({ title: 'Someone else changed this workflow' }));
    expect(notice()!.actions.map(action => action.label)).toEqual(['Load latest', 'Save mine as a copy']);

    await act(async () => { notice()!.actions[0].onClick('cloud-save-wf'); });
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Theirs'));
    await run(result);
    expect(submittedRevisions().at(-1)).toBe(website.rows.get('wf')!.updatedAt);
    expect(submittedRows()).toEqual(['wf', 'wf']);
  });
});

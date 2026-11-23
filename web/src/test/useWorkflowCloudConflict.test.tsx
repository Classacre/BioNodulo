import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import type { WorkflowRow } from '../api/website';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { cloudConfigAtom } from '../state/appAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';

type StoredRow = WorkflowRow & { updatedAt: string };

/**
 * The website's workflow routes over fetch, as far as the editor's saves use
 * them: a PUT that names a revision is refused with 409 once the row has moved
 * on, and every accepted PUT gives the row a new revision.
 */
function fakeWebsite(rows: StoredRow[]) {
  let clock = Date.parse('2026-11-19T10:00:00.000Z');
  const tick = () => new Date(clock += 1000).toISOString();
  const table = new Map(rows.map(row => [row.id, { ...row }]));
  const puts: Array<{ id: string; body: Record<string, unknown>; status: number }> = [];
  const runs: string[] = [];
  const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(input).replace(/^\/api/, '');
    const method = (init.method || 'GET').toUpperCase();
    const body = typeof init.body === 'string' ? JSON.parse(init.body) as Record<string, unknown> : {};
    if (path === '/workflows' && method === 'GET') return reply(200, { success: true, data: [...table.values()].map(({ id, name }) => ({ id, name, description: null })) });
    if (path === '/runs' && method === 'POST') {
      runs.push(String(body.workflowId));
      return reply(200, { success: true, data: { runId: `run-${runs.length}` } });
    }
    const id = /^\/workflows\/([^/]+)$/.exec(path)?.[1];
    const row = id ? table.get(id) : undefined;
    if (!id || !row) return reply(404, { success: false, error: 'Workflow not found' });
    if (method === 'GET') return reply(200, { success: true, data: row });
    if (method === 'PUT') {
      if (body.expectedUpdatedAt !== undefined && body.expectedUpdatedAt !== row.updatedAt) {
        puts.push({ id, body, status: 409 });
        return reply(409, { success: false, error: 'Workflow changed since it was opened. Reload and reconcile the latest version before saving.' });
      }
      Object.assign(row, { name: body.name, definition: body.definition, updatedAt: tick() });
      puts.push({ id, body, status: 200 });
      return reply(200, { success: true, data: row });
    }
    return reply(405, { success: false, error: 'Unsupported' });
  });
  return {
    fetchMock, table, puts, runs,
    /** Someone else saves the row from another editor. */
    saveElsewhere(id: string, name: string) {
      Object.assign(table.get(id)!, { name, updatedAt: tick() });
    },
  };
}

function row(id: string, name: string): StoredRow {
  return { id, name, description: null, definition: { nodes: [], edges: [] }, updatedAt: '2026-11-19T09:00:00.000Z' };
}

function cloudEditor() {
  const store = createStore();
  store.set(cloudConfigAtom, {
    cloudMode: false, editorMode: true,
    user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
    plan: null, credits: null, accountUrl: null, clerkPublishableKey: null, oauth: null,
  });
  const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
  return renderHook(() => useWorkflow(), { wrapper });
}

const notice = (id: string) => getNotificationsSnapshot().find(notification => notification.id === `cloud-save-${id}`);

describe('two editors saving the same cloud workflow', () => {
  let website: ReturnType<typeof fakeWebsite>;

  beforeEach(() => {
    dismissAllNotifications();
    website = fakeWebsite([row('wf', 'Shared workflow')]);
    vi.stubGlobal('fetch', website.fetchMock);
    writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    dismissAllNotifications();
  });

  it('refuses the later save instead of overwriting, keeps the draft, and offers the newer version', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    website.saveElsewhere('wf', 'Theirs');

    act(() => result.current.updateWorkflow(0, { name: 'Mine' }));
    await waitFor(() => expect(result.current.cloudSaveStates.wf).toMatchObject({ phase: 'error', conflict: true }), { timeout: 4000 });
    expect(website.puts).toEqual([expect.objectContaining({ id: 'wf', status: 409 })]);
    expect(website.puts[0].body.expectedUpdatedAt).toBe('2026-11-19T09:00:00.000Z');
    expect(website.table.get('wf')!.name).toBe('Theirs');
    expect(result.current.activeWorkflow.name).toBe('Mine');
    expect([...result.current.dirtyIds]).toEqual(['wf']);
    await waitFor(() => expect(notice('wf')).toBeDefined());
    expect(notice('wf')).toMatchObject({ tone: 'warning', title: 'Someone else changed this workflow' });
    expect(notice('wf')!.actions.map(action => action.label)).toEqual(['Load latest', 'Save mine as a copy']);

    // More edits stay in the tab and are not sent.
    act(() => result.current.updateWorkflow(0, { name: 'Mine, edited again' }));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 1500)); });
    expect(website.puts).toHaveLength(1);
    expect(notice('wf')).toBeDefined();

    // Loading the newer version replaces the draft and ends the conflict.
    await act(async () => { notice('wf')!.actions[0].onClick('cloud-save-wf'); });
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Theirs'));
    expect(result.current.cloudSaveStates).toEqual({});
    expect([...result.current.dirtyIds]).toEqual([]);
    expect(notice('wf')).toBeUndefined();

    // From there on this editor saves against the revision it loaded.
    act(() => result.current.updateWorkflow(0, { name: 'Ours' }));
    await waitFor(() => expect(website.table.get('wf')!.name).toBe('Ours'), { timeout: 4000 });
    expect(website.puts.map(put => put.status)).toEqual([409, 200]);
    await waitFor(() => expect(result.current.cloudSaveStates).toEqual({}));
  }, 15000);

  it('keeps saving its own edits one after another without a conflict', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    act(() => result.current.updateWorkflow(0, { name: 'First' }));
    await waitFor(() => expect(website.table.get('wf')!.name).toBe('First'), { timeout: 4000 });
    // Saved at once (as a build does), then edited again: each save names the revision of the one before.
    act(() => result.current.updateWorkflow(0, { name: 'Second' }));
    await act(async () => { await result.current.saveCloudWorkflowNow(result.current.workflows[0]); });
    act(() => result.current.updateWorkflow(0, { name: 'Third' }));
    await waitFor(() => expect(website.table.get('wf')!.name).toBe('Third'), { timeout: 4000 });
    expect(website.puts.map(put => put.status)).toEqual([200, 200, 200]);
    expect(notice('wf')).toBeUndefined();
  }, 15000);

  it('does not start a run from a row someone else changed', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    website.saveElsewhere('wf', 'Theirs');
    act(() => result.current.updateWorkflow(0, { name: 'Mine' }));
    await expect(act(async () => {
      await result.current.submitRun(result.current.activeWorkflow);
    })).rejects.toThrow('Workflow changed since it was opened');
    expect(website.runs).toEqual([]);
    expect(website.table.get('wf')!.name).toBe('Theirs');
    await waitFor(() => expect(result.current.cloudSaveStates.wf).toMatchObject({ phase: 'error', conflict: true }));

    // A run of a saved workflow stores it with its revision and goes ahead.
    await act(async () => { notice('wf')!.actions[0].onClick('cloud-save-wf'); });
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Theirs'));
    await act(async () => { await result.current.submitRun(result.current.activeWorkflow); });
    expect(website.runs).toEqual(['wf']);
  }, 15000);
});

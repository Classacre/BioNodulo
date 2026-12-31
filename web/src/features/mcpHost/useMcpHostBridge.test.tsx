import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OpenContext } from '../../mcp/hostUtils';
import { installMcpRuntime, type McpCloudRuntime } from '../../mcp/runtime';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import { getRuns, setRuns } from '../../state/runs';
import type { Workflow } from '../../types';
import { useMcpHostBridge, type McpHostBridgeInput } from './useMcpHostBridge';

const website = vi.hoisted(() => ({ getCloudRunForPolling: vi.fn() }));
vi.mock('../../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/website')>(),
  getCloudRunForPolling: website.getCloudRunForPolling,
}));

const t = ((key: string) => key) as unknown as TFunction;
const workflow = (id: string): Workflow => ({ id, name: id, nodes: [], edges: [] } as unknown as Workflow);

/** An MCP host that asks the editor to open things. */
function host() {
  const listeners = new Set<(context: OpenContext) => void>();
  const runtime = {
    teamId: 'team',
    onOpen: (listener: (context: OpenContext) => void) => { listeners.add(listener); return () => listeners.delete(listener); },
    host: { context: vi.fn(async () => undefined), canFullscreen: () => false },
  };
  installMcpRuntime(runtime as unknown as McpCloudRuntime);
  return { open: (context: OpenContext) => { for (const listener of listeners) listener(context); } };
}

function input(patch: Partial<McpHostBridgeInput> = {}): McpHostBridgeInput {
  return {
    activeWorkflow: workflow('wf'), cloudRestored: true, cloudSaveStates: {}, teamId: 'team',
    openCloudWorkflow: vi.fn(async () => true), t, ...patch,
    cloudRuns: { poll: vi.fn(), learnSource: vi.fn(), follow: vi.fn(), startedElsewhere: vi.fn(async () => []), ...patch.cloudRuns },
  };
}

const failures = () => getNotificationsSnapshot().filter(item => item.title === 'mcpHost.cloudRunLoadFailed');

beforeEach(() => {
  website.getCloudRunForPolling.mockReset();
  dismissAllNotifications();
});
afterEach(() => {
  installMcpRuntime(undefined);
  setRuns([]);
});

describe('a cloud run the MCP host asks to see', () => {
  it('is tried once per request when it cannot be read, however often the open workflow changes', async () => {
    website.getCloudRunForPolling.mockRejectedValue(new Error('Cloud status check failed (404).'));
    const { open } = host();
    const { rerender } = renderHook((props: McpHostBridgeInput) => useMcpHostBridge(props), { initialProps: input() });

    await act(async () => { open({ workflow_id: 'wf', run_id: 'gone' }); });
    await vi.waitFor(() => expect(failures()).toHaveLength(1));
    for (const id of ['wf', 'other', 'wf']) {
      await act(async () => { rerender(input({ activeWorkflow: { ...workflow(id), name: `${id} edited` } })); });
    }
    expect(website.getCloudRunForPolling).toHaveBeenCalledOnce();
    expect(failures()).toHaveLength(1);

    // The host asks again: that is a new request, tried again.
    dismissAllNotifications();
    await act(async () => { open({ workflow_id: 'wf', run_id: 'gone' }); });
    await vi.waitFor(() => expect(website.getCloudRunForPolling).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(failures()).toHaveLength(1));
  });

  it('is listed and followed once it can be read, and not added again on the next render', async () => {
    website.getCloudRunForPolling.mockResolvedValue({
      id: 'run', workflowId: 'wf', status: 'running', logs: '', errorMessage: null, createdAt: '2026-12-01T00:00:00Z',
      workflowContext: { executionNodeIds: ['a'], workflowName: 'Cloud graph' },
    });
    const { open } = host();
    const props = input();
    const { rerender } = renderHook((current: McpHostBridgeInput) => useMcpHostBridge(current), { initialProps: props });

    await act(async () => { open({ workflow_id: 'wf', run_id: 'run' }); });
    await vi.waitFor(() => expect(props.cloudRuns.poll).toHaveBeenCalledOnce());
    expect(props.cloudRuns.poll).toHaveBeenCalledWith('run', { workflow_id: 'wf', workflow_name: 'Cloud graph' });
    expect(getRuns().map(run => [run.run_id, run.status, run.workflow_name])).toEqual([['run', 'running', 'Cloud graph']]);
    // The canvas shows its steps once the graph it ran is known.
    expect(props.cloudRuns.learnSource).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'run', workflowId: 'wf', createdAt: '2026-12-01T00:00:00Z' }));
    // Its steps are the monitor's to read: the run is asked for without its log.
    expect(website.getCloudRunForPolling).toHaveBeenCalledWith('run', expect.any(AbortSignal), 'none');

    await act(async () => { rerender({ ...props, activeWorkflow: { ...workflow('wf'), name: 'edited' } }); });
    expect(website.getCloudRunForPolling).toHaveBeenCalledOnce();
  });

  it('opens the workflow a run belongs to before it lists the run', async () => {
    website.getCloudRunForPolling.mockResolvedValue({ id: 'run', workflowId: 'theirs', status: 'completed', logs: '', errorMessage: null, createdAt: null });
    const { open } = host();
    const props = input();
    const { rerender } = renderHook((current: McpHostBridgeInput) => useMcpHostBridge(current), { initialProps: props });

    await act(async () => { open({ run_id: 'run' }); });
    await vi.waitFor(() => expect(props.openCloudWorkflow).toHaveBeenCalledWith('theirs'));
    expect(props.cloudRuns.poll).not.toHaveBeenCalled();

    await act(async () => { rerender({ ...props, activeWorkflow: workflow('theirs') }); });
    await vi.waitFor(() => expect(props.cloudRuns.poll).toHaveBeenCalledOnce());
    expect(website.getCloudRunForPolling).toHaveBeenCalledTimes(2);
  });

  it('is idle outside an MCP host', () => {
    const { result } = renderHook(() => useMcpHostBridge(input()));
    expect(result.current.onHostFullscreen).toBeUndefined();
    expect(website.getCloudRunForPolling).not.toHaveBeenCalled();
  });
});

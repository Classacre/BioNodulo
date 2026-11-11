import { act, renderHook } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const websiteMocks = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(),
  getCloudWorkflow: vi.fn(),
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
import { WebsiteApiError } from '../api/website';
import { cloudConfigAtom } from '../state/appAtoms';

// The desktop app signed in to a cloud account: local mode, website at accountUrl.
function desktopWrapper() {
  const store = createStore();
  store.set(cloudConfigAtom, {
    cloudMode: false, editorMode: false, user: null, team: null, plan: null, credits: null,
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
  groups: [],
  outputs: {},
  parameters: [{ name: 'tiny_sam', type: 'SAM', required: true }],
};

describe('useWorkflow cloud submission', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    websiteMocks.createCloudWorkflow.mockResolvedValue({
      ...workflow,
      id: 'wf-cloud-server',
    });
    websiteMocks.saveCloudWorkflow.mockResolvedValue({ id: workflow.id });
    websiteMocks.submitCloudRun.mockResolvedValue({ runId: 'run-cloud' });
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

    expect(websiteMocks.createCloudWorkflow).toHaveBeenCalledWith('Cloud canary', {
      clientRequestId: expect.stringMatching(/^[0-9a-f-]{36}$/), workflow,
    });
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).toHaveBeenCalledWith(
      'wf-cloud-server',
      undefined,
      inputs,
      parameters,
    );
  });

  it('reuses one cloud row for repeated Run on Cloud submissions of the same workflow', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    const edited = { ...workflow, name: 'Cloud canary v2' };

    await act(async () => { await result.current.submitRun(workflow, { forceCloud: true }); });
    await act(async () => { await result.current.submitRun(edited, { forceCloud: true }); });

    expect(websiteMocks.createCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(websiteMocks.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(websiteMocks.saveCloudWorkflow).toHaveBeenCalledWith({ ...edited, id: 'wf-cloud-server' });
    expect(websiteMocks.submitCloudRun.mock.calls.map(call => call[0])).toEqual(['wf-cloud-server', 'wf-cloud-server']);
  });

  it('creates a new row when the remembered cloud workflow no longer exists', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    await act(async () => { await result.current.submitRun(workflow, { forceCloud: true }); });
    websiteMocks.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Workflow not found', 404));
    websiteMocks.createCloudWorkflow.mockResolvedValueOnce({ ...workflow, id: 'wf-cloud-replacement' });

    await act(async () => { await result.current.submitRun(workflow, { forceCloud: true }); });
    await act(async () => { await result.current.submitRun(workflow, { forceCloud: true }); });

    const requestIds = websiteMocks.createCloudWorkflow.mock.calls.map(call => call[1].clientRequestId);
    expect(requestIds).toHaveLength(2);
    expect(requestIds[0]).not.toBe(requestIds[1]);
    expect(websiteMocks.submitCloudRun.mock.calls.map(call => call[0]))
      .toEqual(['wf-cloud-server', 'wf-cloud-replacement', 'wf-cloud-replacement']);
  });

  it('replays the creation key after a lost response and saves the current definition', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    websiteMocks.createCloudWorkflow.mockRejectedValueOnce(new Error('network down'));
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('network down');

    await act(async () => { await result.current.submitRun(workflow, { forceCloud: true }); });

    const [first, second] = websiteMocks.createCloudWorkflow.mock.calls.map(call => call[1].clientRequestId);
    expect(second).toBe(first);
    expect(websiteMocks.saveCloudWorkflow).toHaveBeenCalledWith({ ...workflow, id: 'wf-cloud-server' });
    expect(websiteMocks.submitCloudRun).toHaveBeenCalledTimes(1);
  });

  it('does not submit when workflow persistence fails', async () => {
    const persistenceError = new Error('workflow persistence failed');
    websiteMocks.createCloudWorkflow.mockRejectedValueOnce(persistenceError);
    const { result } = renderHook(() => useWorkflow());

    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('workflow persistence failed');

    expect(loggingMocks.logError).toHaveBeenCalledWith('cloud.run.save', persistenceError);
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('does not submit when saving the remembered cloud row fails', async () => {
    const { result } = renderHook(() => useWorkflow(), { wrapper: desktopWrapper() });
    await act(async () => { await result.current.submitRun(workflow, { forceCloud: true }); });
    const persistenceError = new WebsiteApiError('Workflow update rejected', 500);
    websiteMocks.saveCloudWorkflow.mockRejectedValueOnce(persistenceError);

    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true });
    })).rejects.toThrow('Workflow update rejected');

    expect(loggingMocks.logError).toHaveBeenCalledWith('cloud.run.save', persistenceError);
    expect(websiteMocks.createCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(websiteMocks.submitCloudRun).toHaveBeenCalledTimes(1);
  });

  it('rejects cloud dry-run previews before reaching a local run endpoint', async () => {
    const { result } = renderHook(() => useWorkflow());
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true, dry_run: true });
    })).rejects.toThrow('Dry-run execution previews');
    expect(websiteMocks.createCloudWorkflow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });

  it('requires explicit provenance bindings for cloud upload keys', async () => {
    const { result } = renderHook(() => useWorkflow());
    await expect(act(async () => {
      await result.current.submitRun(workflow, { forceCloud: true,
        parameters: { tiny_sam: 'uploads/team-id/verified__tiny.sam' },
      });
    })).rejects.toThrow('uploads/team-id/verified__tiny.sam');
    expect(websiteMocks.createCloudWorkflow).not.toHaveBeenCalled();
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

    expect(websiteMocks.createCloudWorkflow).not.toHaveBeenCalled();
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

    expect(websiteMocks.createCloudWorkflow).not.toHaveBeenCalled();
    expect(websiteMocks.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(websiteMocks.submitCloudRun).not.toHaveBeenCalled();
  });
});

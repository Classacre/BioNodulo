import { renderHook, act } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiPost, apiRequest } from '../api/client';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import type { Workflow } from '../types';

vi.mock('../api/client', () => ({
  apiPost: vi.fn(),
  apiRequest: vi.fn(),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

beforeEach(() => {
  loggingMock.logError.mockReset();
});

describe('useWorkflow normalization', () => {
  it('uses the active locale for newly-created empty workflow names', async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    const { result } = renderHook(() => useWorkflow());

    expect(result.current.activeWorkflow.name).toBe('Sin título');
    expect(result.current.activeWorkflow.name).not.toBe('Untitled');

    act(() => {
      result.current.addTab();
    });

    // Numbered, so that two new tabs can be told apart in the strip and in Recently closed.
    expect(result.current.activeWorkflow.name).toBe('Sin título (2)');
    expect(result.current.workflows.map(workflow => workflow.name)).toEqual(['Sin título', 'Sin título (2)']);
  });

  it('normalizes legacy persisted workflows to an empty workflow parameter array', () => {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({
      workflows: [{
        id: 'legacy-wf',
        version: '2.0',
        app: 'bionodulo',
        name: 'Legacy workflow',
        description: '',
        nodes: [],
        edges: [],
        outputs: {},
      }],
      activeIndex: 0,
    }));

    const { result } = renderHook(() => useWorkflow());

    expect(result.current.activeWorkflow.parameters).toEqual([]);
  });
});

describe('useWorkflow resolve', () => {
  beforeEach(() => {
    vi.mocked(apiPost).mockReset();
  });

  it('logs swallowed manager resolve failures with a stable scope', async () => {
    const workflow = {
      id: 'wf-resolve',
      version: '2.0',
      app: 'bionodulo',
      name: 'Resolve workflow',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
    } as Workflow;
    const resolveError = new Error('resolve unavailable');
    vi.mocked(apiPost).mockRejectedValueOnce(resolveError);
    const { result } = renderHook(() => useWorkflow());

    let report: Awaited<ReturnType<typeof result.current.resolve>> | undefined;
    await act(async () => {
      report = await result.current.resolve(workflow);
    });

    expect(report).toBeNull();
    expect(result.current.resolveReport).toBeNull();
    expect(apiPost).toHaveBeenCalledWith('/manager/resolve', { workflow });
    expect(loggingMock.logError).toHaveBeenCalledWith('workflow.resolve', resolveError);
  });
});

describe('useWorkflow submitRun', () => {
  beforeEach(() => {
    vi.mocked(apiRequest).mockReset();
  });

  it('posts runtime workflow parameter overrides to the run API', async () => {
    const workflow = {
      id: 'wf-1',
      version: '2.0',
      app: 'bionodulo',
      name: 'Parameterized workflow',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
      parameters: [
        { name: 'sample_id', type: 'STRING', required: true },
      ],
    } as Workflow;
    vi.mocked(apiRequest).mockResolvedValueOnce(new Response(JSON.stringify({
      run_id: 'run-1',
      status: 'pending',
      workflow_name: 'Parameterized workflow',
      node_statuses: [],
      node_outputs: {},
      execution_plan: [],
      previews: {},
      artifacts: {},
    })));
    const { result } = renderHook(() => useWorkflow());

    await act(async () => {
      await result.current.submitRun(workflow, {
        no_cache: true,
        parameters: { sample_id: 'S1' },
      });
    });

    expect(apiRequest).toHaveBeenCalledWith('/runs', {
      method: 'POST',
      json: expect.objectContaining({
        workflow,
        workflow_id: 'wf-1',
        no_cache: true,
        parameters: { sample_id: 'S1' },
      }),
    });
  });

  it('posts backend preview options to the run API payload', async () => {
    const workflow = {
      id: 'wf-preview',
      version: '2.0',
      app: 'bionodulo',
      name: 'Previewable workflow',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
      parameters: [
        { name: 'sample_id', type: 'STRING', required: true },
      ],
    } as Workflow;
    const resumeCheckpoint = {
      run_id: 'run-source',
      node_outputs: {
        fastqc: { report: 'fastqc.html' },
      },
    };
    vi.mocked(apiRequest).mockResolvedValueOnce(new Response(JSON.stringify({
      run_id: 'run-preview',
      status: 'pending',
      workflow_name: 'Previewable workflow',
      node_statuses: [],
      node_outputs: {},
      execution_plan: [],
      previews: {},
      artifacts: {},
    })));
    const { result } = renderHook(() => useWorkflow());

    await act(async () => {
      await result.current.submitRun(workflow, {
        name: 'Preview run',
        environment: 'local',
        no_cache: false,
        force_nodes: ['fastqc'],
        target_nodes: ['multiqc'],
        parameters: { sample_id: 'S1' },
        dry_run: true,
        resume_checkpoint: resumeCheckpoint,
      });
    });

    expect(apiRequest).toHaveBeenCalledWith('/runs', {
      method: 'POST',
      json: {
        workflow,
        workflow_id: 'wf-preview',
        name: 'Preview run',
        no_cache: false,
        environment: 'local',
        force_nodes: ['fastqc'],
        target_nodes: ['multiqc'],
        parameters: { sample_id: 'S1' },
        dry_run: true,
        resume_checkpoint: resumeCheckpoint,
      },
    });
  });

  it('uses the active locale for unnamed submitted run payloads', async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    const workflow = {
      id: 'wf-empty-name',
      version: '2.0',
      app: 'bionodulo',
      name: '',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
    } as Workflow;
    vi.mocked(apiRequest).mockResolvedValueOnce(new Response(JSON.stringify({
      run_id: 'run-empty-name',
      status: 'pending',
      workflow_name: 'Sin título',
      node_statuses: [],
      node_outputs: {},
      execution_plan: [],
      previews: {},
      artifacts: {},
    })));
    const { result } = renderHook(() => useWorkflow());

    await act(async () => {
      await result.current.submitRun(workflow);
    });

    expect(apiRequest).toHaveBeenCalledWith('/runs', {
      method: 'POST',
      json: expect.objectContaining({
        workflow,
        workflow_id: 'wf-empty-name',
        name: 'Sin título',
      }),
    });
  });
});

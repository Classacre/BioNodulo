import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const clientMocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
const loggingMocks = vi.hoisted(() => ({ logError: vi.fn() }));

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()), ...clientMocks,
}));
vi.mock('../state/logging', () => loggingMocks);

import { useWorkflow } from '../hooks/workflow/useWorkflow';

const workflow: Workflow = {
  id: 'wf-validate', version: '2.0', app: 'bionodulo', name: 'Validate me', description: '',
  nodes: [], edges: [], groups: [], outputs: {},
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(res => { resolve = res; });
  return { promise, resolve };
}

describe('useWorkflow validate', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('keeps the last known result when a validate request fails instead of marking the workflow valid', async () => {
    const { result } = renderHook(() => useWorkflow());
    clientMocks.apiPost.mockResolvedValueOnce({ valid: false, errors: ['x'] });
    await act(async () => {
      await expect(result.current.validate(workflow)).resolves.toEqual({ valid: false, errors: ['x'] });
    });
    expect(clientMocks.apiPost).toHaveBeenCalledWith('/workflow/validate', { workflow });
    expect(result.current.validation).toEqual({ valid: false, errors: ['x'] });

    const failure = new Error('server unreachable');
    clientMocks.apiPost.mockRejectedValueOnce(failure);
    await act(async () => {
      await expect(result.current.validate(workflow)).resolves.toBeNull();
    });
    expect(result.current.validation).toEqual({ valid: false, errors: ['x'] });
    expect(loggingMocks.logError).toHaveBeenCalledWith('workflow.validate', failure);
  });

  it('keeps the newest of two overlapping validate requests when the older one answers last', async () => {
    const { result } = renderHook(() => useWorkflow());
    const older = deferred<{ valid: boolean; errors: string[] }>();
    const newer = deferred<{ valid: boolean; errors: string[] }>();
    clientMocks.apiPost.mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);

    let olderCall!: Promise<unknown>;
    let newerCall!: Promise<unknown>;
    act(() => {
      olderCall = result.current.validate(workflow);
      newerCall = result.current.validate(workflow);
    });
    await act(async () => {
      newer.resolve({ valid: false, errors: ['newer'] });
      await newerCall;
    });
    expect(result.current.validation).toEqual({ valid: false, errors: ['newer'] });

    await act(async () => {
      older.resolve({ valid: true, errors: [] });
      // The older caller still gets its own answer; only the indicator ignores it.
      await expect(olderCall).resolves.toEqual({ valid: true, errors: [] });
    });
    expect(result.current.validation).toEqual({ valid: false, errors: ['newer'] });
  });
});

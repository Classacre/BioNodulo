import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const clientMocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
const loggingMocks = vi.hoisted(() => ({ logError: vi.fn() }));

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()), ...clientMocks,
}));
vi.mock('../state/logging', () => loggingMocks);

import { getDefaultStore } from 'jotai';
import { engineIssuesAtom } from '../features/issues/issuesStore';
import { useWorkflow } from '../hooks/workflow/useWorkflow';

const workflow: Workflow = {
  id: 'wf-validate', version: '2.0', app: 'bionodulo', name: 'Validate me', description: '',
  nodes: [], edges: [], outputs: {},
};

const found = () => getDefaultStore().get(engineIssuesAtom).found.map(({ issue }) => issue.message.values?.text);
const refused = (text: string) => ({ valid: false, errors: [text], node_errors: {}, graph_errors: [{ code: 'cycle', message: text }] });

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
    clientMocks.apiPost.mockResolvedValueOnce(refused('x'));
    await act(async () => {
      await expect(result.current.validate(workflow)).resolves.toMatchObject({ valid: false, errors: ['x'] });
    });
    expect(clientMocks.apiPost).toHaveBeenCalledWith('/workflow/validate', { workflow });
    expect(found()).toEqual(['x']);

    const failure = new Error('server unreachable');
    clientMocks.apiPost.mockRejectedValueOnce(failure);
    await act(async () => {
      await expect(result.current.validate(workflow)).resolves.toEqual({ valid: false, errors: [], unavailable: true });
    });
    expect(found()).toEqual(['x']);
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
      newer.resolve(refused('newer'));
      await newerCall;
    });
    expect(found()).toEqual(['newer']);

    await act(async () => {
      older.resolve({ valid: true, errors: [] });
      // The older caller still gets its own answer; only the issue list ignores it.
      await expect(olderCall).resolves.toEqual({ valid: true, errors: [] });
    });
    expect(found()).toEqual(['newer']);
  });

  it('says what is wrong with a required value that holds only asterisks, and asks for one that is not set', async () => {
    const { result } = renderHook(() => useWorkflow());
    const answer = (message: string) => ({
      valid: false, errors: [message], graph_errors: [],
      node_errors: { n: [{ code: 'missing_required_value', input: 'url', message }] },
    });
    const holding = (url: string): Workflow => ({ ...workflow, nodes: [{
      id: 'n', type: 'http_request', position: [0, 0], params: { url },
      node_info: { input_types: { required: { url: ['STRING', {}] } } },
    }] } as unknown as Workflow);
    const messages = () => getDefaultStore().get(engineIssuesAtom).found.map(({ issue }) => issue);

    clientMocks.apiPost.mockResolvedValueOnce(answer("Node 'n' (http_request): 'url' holds *** where a credential belongs."));
    await act(async () => { await result.current.validate(holding('https://***@h.org')); });
    const [masked] = messages();
    expect(masked).toMatchObject({ input: 'url', nodeId: 'n', kind: 'value', message: {
      key: 'issues.engine', values: { text: "'url' holds *** where a credential belongs." } } });

    clientMocks.apiPost.mockResolvedValueOnce(answer("Node 'n' (http_request) missing required input 'url'"));
    await act(async () => { await result.current.validate(holding('')); });
    expect(messages()).toHaveLength(1);
    expect(messages()[0]).toMatchObject({ id: masked.id, input: 'url', message: { key: 'issues.set' } });
  });
});

import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DoiFlowDeps } from '../../doi/doiFlow';
import { saveMarks } from '../auditLog/saveMarks';
// Loaded with the first link; here before the tests, which wait for it a second at most.
import './followDoiLink';
import { useDoiFlow, type DoiFlowHost } from './useDoiFlow';
import type { OpenWorkflow } from '../workflow/openWorkflow';

const flow = vi.hoisted(() => ({ runDoiFlow: vi.fn(), deps: null as DoiFlowDeps | null }));
vi.mock('../../doi/doiFlow', () => ({
  runDoiFlow: (doi: string, deps: DoiFlowDeps) => { flow.deps = deps; return flow.runDoiFlow(doi, deps); },
}));

const t = ((key: string) => key) as unknown as TFunction;

function host(patch: Partial<DoiFlowHost> = {}): DoiFlowHost {
  return {
    editorMode: true, configResolved: true, catalogueLoaded: true, cloudRestored: true, objectInfo: {},
    signedIn: true, cloudConfig: null, workflowsRef: { current: [] },
    addWorkflow: vi.fn(() => 'doi-tab'), addCloudWorkflow: vi.fn(), setWorkflow: vi.fn(), updateWorkflow: vi.fn(),
    saveCloudWorkflowNow: vi.fn(async () => undefined), canvasRef: { current: { frameWorkflow: vi.fn() } }, t,
    ...patch,
  };
}

beforeEach(() => {
  flow.runDoiFlow.mockReset().mockResolvedValue(undefined);
  flow.deps = null;
  window.history.replaceState(null, '', '/build?doi=10.1%2Fpaper&keep=1');
});
afterEach(() => { window.history.replaceState(null, '', '/'); });

describe('the DOI link', () => {
  it('is taken out of the address at start and built once the editor is ready', async () => {
    const { rerender } = renderHook((props: DoiFlowHost) => useDoiFlow(props), { initialProps: host({ cloudRestored: false }) });

    expect(new URLSearchParams(window.location.search).get('doi')).toBeNull();
    expect(new URLSearchParams(window.location.search).get('from-doi')).toBe('10.1/paper');
    expect(new URLSearchParams(window.location.search).get('keep')).toBe('1');
    await act(async () => {});
    expect(flow.runDoiFlow).not.toHaveBeenCalled();

    await act(async () => { rerender(host()); });
    await vi.waitFor(() => expect(flow.runDoiFlow).toHaveBeenCalledOnce());
    expect(flow.runDoiFlow.mock.calls[0][0]).toBe('10.1/paper');

    await act(async () => { rerender(host({ objectInfo: { other: {} as never } })); });
    expect(flow.runDoiFlow).toHaveBeenCalledOnce();
  });

  it('frames and checks the tab it built in, wherever the tabs went meanwhile', async () => {
    const tabs: { current: OpenWorkflow[] } = { current: [] };
    const props = host({ workflowsRef: tabs });
    renderHook(() => useDoiFlow(props));
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    const deps = flow.deps!;

    deps.addLocalTab('Paper');
    tabs.current = [{ id: 'other', name: 'Other', nodes: [], edges: [] } as unknown as OpenWorkflow,
      { id: 'doi-tab', name: 'Paper', nodes: [], edges: [] } as unknown as OpenWorkflow];
    deps.frameWorkflow();
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledWith('doi-tab');
    expect(() => deps.assertTargetTabOpen()).not.toThrow();
    deps.renameActive('The paper');
    expect(props.updateWorkflow).toHaveBeenCalledWith(1, { name: 'The paper' });

    tabs.current = tabs.current.slice(0, 1);
    expect(() => deps.assertTargetTabOpen()).toThrow('DOI workflow tab was closed');
  });

  it('marks what the AI read in the paper, in the tab it is built in', async () => {
    renderHook(() => useDoiFlow(host()));
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    flow.deps!.addLocalTab('Paper');
    expect(saveMarks.of('doi-tab')).toEqual({});
    flow.deps!.noteAssistant!();
    expect(saveMarks.of('doi-tab').assistant).toBeDefined();
  });

  it('starts nothing outside the hosted editor', async () => {
    renderHook(() => useDoiFlow(host({ editorMode: false })));
    await act(async () => {});
    expect(flow.runDoiFlow).not.toHaveBeenCalled();
  });
});

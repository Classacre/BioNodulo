import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DoiFlowDeps } from '../../doi/doiFlow';
import { getNotificationsSnapshot } from '../../state/notifications';
import { saveMarks } from '../auditLog/saveMarks';
import { workflowDocuments } from '../workflow/documents';
// Loaded with the first link; here before the tests, which wait for it a second at most.
import './followDoiLink';
import { useDoiFlow, type DoiFlowHost } from './useDoiFlow';
import type { OpenWorkflow } from '../workflow/openWorkflow';

const flow = vi.hoisted(() => ({ runDoiFlow: vi.fn(), deps: null as DoiFlowDeps | null, agreeToPaperCost: vi.fn() }));
vi.mock('../../doi/paperCost', () => ({ agreeToPaperCost: flow.agreeToPaperCost, agreeToUploadCost: vi.fn() }));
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

  it('builds as a guest where nobody is signed in, and asks the website as one', async () => {
    renderHook(() => useDoiFlow(host({ signedIn: false })));
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    // No cloud tab is tried, and nothing speaks of a failed save.
    expect(flow.deps!.signedIn).toBe(false);
  });

  it('puts the link back for a reload, and calls nobody a guest whom Clerk knows', async () => {
    const { rerender } = renderHook((props: DoiFlowHost) => useDoiFlow(props), { initialProps: host({ signedIn: false }) });
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    flow.deps!.restoreLink();
    const address = new URLSearchParams(window.location.search);
    expect([address.get('doi'), address.get('from-doi'), address.get('keep')]).toEqual(['10.1/paper', null, '1']);

    const banner = () => getNotificationsSnapshot().filter(item => item.id === 'doi-guest-banner').length;
    rerender(host({ signedIn: true }));
    flow.deps!.notify.guestBanner();
    expect(banner()).toBe(0);
    rerender(host({ signedIn: false }));
    flow.deps!.notify.guestBanner();
    expect(banner()).toBe(1);
  });

  it('goes on in its tab when a guest signs in meanwhile and the tab gets its row', async () => {
    const tabs: { current: OpenWorkflow[] } = { current: [] };
    const props = host({ signedIn: false, workflowsRef: tabs, addWorkflow: vi.fn(() => 'guest-tab') });
    renderHook(() => useDoiFlow(props));
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    flow.deps!.addLocalTab('Paper');
    workflowDocuments.rename('guest-tab', 'row-1');
    tabs.current = [{ id: 'other' }, { id: 'row-1' }] as unknown as OpenWorkflow[];
    expect(() => flow.deps!.assertTargetTabOpen()).not.toThrow();
    flow.deps!.renameActive('The paper');
    expect(props.updateWorkflow).toHaveBeenCalledWith(1, { name: 'The paper' });
    flow.deps!.frameWorkflow();
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledWith('row-1');
    flow.deps!.noteAssistant!();
    expect(saveMarks.of('row-1').assistant).toBeDefined();
  });

  it('marks what the AI read in the paper, in the tab it is built in', async () => {
    renderHook(() => useDoiFlow(host()));
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    flow.deps!.addLocalTab('Paper');
    expect(saveMarks.of('doi-tab')).toEqual({});
    flow.deps!.noteAssistant!();
    expect(saveMarks.of('doi-tab').assistant).toBeDefined();
  });

  it('asks for the cost of the paper, and counts the time of the analysis from the answer on', async () => {
    const { result } = renderHook(() => useDoiFlow(host({ signedIn: false })));
    await vi.waitFor(() => expect(flow.deps).not.toBeNull());
    const before = result.current.telemetry.startedAt!;
    vi.spyOn(Date, 'now').mockReturnValue(before + 60_000);

    flow.agreeToPaperCost.mockResolvedValueOnce(null);
    await act(async () => { await expect(flow.deps!.agreeToCost('10.1/paper')).resolves.toBeNull(); });
    expect(result.current.telemetry.startedAt).toBe(before);

    flow.agreeToPaperCost.mockResolvedValueOnce({ uploadCost: 'About 15 credits.' });
    await act(async () => { await expect(flow.deps!.agreeToCost('10.1/paper')).resolves.toEqual({ uploadCost: 'About 15 credits.' }); });
    expect(result.current.telemetry.startedAt).toBe(before + 60_000);
    // Whether somebody is signed in, and not that the editor is the hosted one.
    expect(flow.agreeToPaperCost).toHaveBeenLastCalledWith('10.1/paper', { signedIn: false, t });
    vi.restoreAllMocks();
  });

  it('starts nothing outside the hosted editor', async () => {
    renderHook(() => useDoiFlow(host({ editorMode: false })));
    await act(async () => {});
    expect(flow.runDoiFlow).not.toHaveBeenCalled();
  });
});

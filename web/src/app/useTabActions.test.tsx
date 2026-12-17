import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { foreignContent } from '../features/runs/foreignContent';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import { toast } from '../state/notifications';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { keptAsDownload, useTabActions, type TabActionsHost } from './useTabActions';

const closeFlow = vi.hoisted(() => ({ closeWorkflowTabs: vi.fn(async () => undefined) }));
vi.mock('../features/workflow/closeTabs', () => closeFlow);

const t = ((key: string) => key) as unknown as TFunction;
const tab = (id: string, name = id): OpenWorkflow => ({ id, name, app: 'bionodulo', version: '2.0', nodes: [], edges: [], groups: [], outputs: {} });

function host(patch: Partial<TabActionsHost> = {}): TabActionsHost {
  return {
    editorMode: true, workflowsRef: { current: [tab('a', 'Alpha'), tab('b')] }, storageScope: LOCAL_BROWSER_STORAGE_SCOPE,
    saveStateOf: () => 'saved', isCloudRow: () => true, markSaved: vi.fn(), saveCloudWorkflowNow: vi.fn(async () => undefined),
    retryCloudSave: vi.fn(), saveAsCopy: vi.fn(async () => undefined), addTab: vi.fn(), newCloudWorkflow: vi.fn(async () => undefined),
    addWorkflow: vi.fn(() => 'copy'), updateWorkflow: vi.fn(), reorderWorkflows: vi.fn(), closeTabs: vi.fn(),
    reopenTabs: vi.fn(async () => undefined), t, ...patch,
  };
}

afterEach(() => vi.restoreAllMocks());

describe('closing a tab keeps a downloaded copy', () => {
  it('of a local tab, unless its write is still on its way', () => {
    const local = keptAsDownload(false);
    expect([local('saved', false), local('pending', false), local('error', false)]).toEqual([true, false, true]);
  });

  it('of a cloud tab only when this browser cannot keep its row', () => {
    const cloud = keptAsDownload(true);
    expect([cloud('saved', true), cloud('saved', false), cloud('pending', true)]).toEqual([true, false, false]);
  });
});

describe('the tab actions', () => {
  it('duplicate a tab under a name of its own, with what it held from a room or the assistant', () => {
    const copy = vi.spyOn(foreignContent, 'copy');
    const props = host();
    const { result } = renderHook(() => useTabActions(props));
    act(() => result.current.duplicateTab(0));

    expect(props.addWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'Alpha' }), { distinctName: true });
    expect(vi.mocked(props.addWorkflow).mock.calls[0][0].id).not.toBe('a');
    expect(copy).toHaveBeenCalledExactlyOnceWith('a', 'copy');
  });

  it('save a cloud tab now, and say why one cannot be saved', async () => {
    const warning = vi.spyOn(toast, 'warning');
    const props = host({ saveStateOf: id => (id === 'b' ? 'conflict' : 'saved') });
    const { result } = renderHook(() => useTabActions(props));

    await act(async () => { await result.current.saveTab('a'); });
    await act(async () => { await result.current.saveTab('b'); });

    expect(props.saveCloudWorkflowNow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'a' }));
    expect(warning).toHaveBeenCalledExactlyOnceWith('workflowTabs.save.conflict');
  });

  it('create the row of a cloud draft instead of saving it', async () => {
    const props = host({ isCloudRow: () => false });
    const { result } = renderHook(() => useTabActions(props));
    await act(async () => { await result.current.saveTab('a'); });
    expect(props.retryCloudSave).toHaveBeenCalledExactlyOnceWith('a');
    expect(props.saveCloudWorkflowNow).not.toHaveBeenCalled();
  });

  it('rename and reorder through the open tabs', () => {
    const props = host();
    const { result } = renderHook(() => useTabActions(props));
    act(() => result.current.renameTab(1, 'Beta'));
    act(() => result.current.reorderTabs(0, 1));
    expect(props.updateWorkflow).toHaveBeenCalledExactlyOnceWith(1, { name: 'Beta' });
    expect(props.reorderWorkflows).toHaveBeenCalledExactlyOnceWith(0, 1);
  });

  it('keep their identity from one render to the next, and act on the tabs as they are when called', () => {
    const first = host();
    const { result, rerender } = renderHook((props: TabActionsHost) => useTabActions(props), { initialProps: first });
    const actions = result.current;
    const next = host();
    rerender(next);

    expect(result.current).toBe(actions);
    act(() => result.current.renameTab(0, 'Renamed'));
    expect(first.updateWorkflow).not.toHaveBeenCalled();
    expect(next.updateWorkflow).toHaveBeenCalledExactlyOnceWith(0, { name: 'Renamed' });
  });

  it('close the tabs as they are once the close flow has loaded, with an edit made while it loaded', async () => {
    const props = host();
    const { result } = renderHook(() => useTabActions(props));
    let closing!: Promise<void>;
    act(() => { closing = result.current.closeTabs(['a']); });
    // An edit lands while the close flow's code is on its way.
    const edited = [{ ...tab('a', 'Alpha'), nodes: [{ id: 'n', type: 'note', position: [0, 0] as [number, number], params: {} }] }, tab('b')];
    props.workflowsRef.current = edited;
    await act(async () => { await closing; });

    expect(closeFlow.closeWorkflowTabs).toHaveBeenCalledOnce();
    const [ids, closeHost] = closeFlow.closeWorkflowTabs.mock.calls[0] as unknown as [string[], { workflows: OpenWorkflow[] }];
    expect(ids).toEqual(['a']);
    expect(closeHost.workflows).toBe(edited);
  });
});


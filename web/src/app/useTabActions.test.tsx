import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { foreignContent } from '../features/runs/foreignContent';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import { toast } from '../state/notifications';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { keptAsDownload, useTabActions, useTabStrip, type TabActionsHost, type TabStripInput } from './useTabActions';

const closeFlow = vi.hoisted(() => ({ closeWorkflowTabs: vi.fn(async () => undefined) }));
vi.mock('../features/workflow/closeTabs', () => closeFlow);

const t = ((key: string) => key) as unknown as TFunction;
const tab = (id: string, name = id): OpenWorkflow => ({ id, name, app: 'bionodulo', version: '2.0', nodes: [], edges: [], outputs: {} });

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

  // A workflow a share link let this person into has no row of theirs: a save
  // to the team's row is refused every time, so a file is the only way to keep
  // work the shared session does not hold.
  it('of a shared tab whose work is not in the session, whatever this browser can keep', () => {
    const cloud = keptAsDownload(true);
    expect([cloud('unsent', false), cloud('unsent', true)]).toEqual([true, true]);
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

  it('keep the work of a shared tab as a file instead of a save the team\'s row would refuse', async () => {
    const download = vi.fn(() => ({ filename: 'shared.json', note: 'Passwords were left out' }));
    vi.doMock('../features/export/exportSpecs', () => ({ downloadWorkflowJson: download, downloadWorkflowsArchive: vi.fn() }));
    const success = vi.spyOn(toast, 'success');
    const props = host({ saveStateOf: () => 'unsent' });
    const { result } = renderHook(() => useTabActions(props));

    await act(async () => { await result.current.saveTab('a'); });

    expect(download).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'a' }), false);
    expect(props.markSaved).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'a' }));
    expect(props.saveCloudWorkflowNow).not.toHaveBeenCalled();
    expect(props.retryCloudSave).not.toHaveBeenCalled();
    expect(success).toHaveBeenCalledExactlyOnceWith('workflowTabs.savedCopy', { message: 'Passwords were left out' });
    vi.doUnmock('../features/export/exportSpecs');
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

describe('the tab strip', () => {
  function strip(patch: Partial<TabStripInput> = {}): TabStripInput {
    const actions = renderHook(() => useTabActions(host())).result.current;
    return {
      workflows: [tab('a', 'Alpha'), tab('b', '')], activeIndex: 0, tabSaves: new Map(), setActiveIndex: vi.fn(), actions, t, ...patch,
    };
  }

  it('names each tab, an unnamed one as untitled, with its save state', () => {
    const input = strip({ tabSaves: new Map([['b', { state: 'pending', where: 'local' }]]) });
    const { result } = renderHook(() => useTabStrip(input));
    expect(result.current.props.tabs).toEqual([
      { id: 'a', name: 'Alpha', save: { state: 'saved', where: 'local' } },
      { id: 'b', name: 'common.untitled', save: { state: 'pending', where: 'local' } },
    ]);
    expect(result.current.names).toEqual({ a: 'Alpha', b: 'common.untitled' });
  });

  it('is the same while only what the tabs hold changes, and new when a name or a save state does', () => {
    const input = strip();
    const { result, rerender } = renderHook((props: TabStripInput) => useTabStrip(props), { initialProps: input });
    const first = result.current;
    const edited = [{ ...tab('a', 'Alpha'), nodes: [{ id: 'n', type: 'fastqc', position: [0, 0] as [number, number], params: {} }] }, tab('b', '')];
    rerender({ ...input, workflows: edited });
    expect(result.current.props).toBe(first.props);
    expect(result.current.names).toBe(first.names);

    rerender({ ...input, workflows: [tab('a', 'Renamed'), tab('b', '')] });
    expect(result.current.props.tabs[0].name).toBe('Renamed');
    expect(result.current.props.onClose).toBe(first.props.onClose);
    const renamed = result.current.props;
    rerender({ ...input, workflows: [tab('a', 'Renamed'), tab('b', '')], tabSaves: new Map([['a', { state: 'pending', where: 'local' }]]) });
    expect(result.current.props).not.toBe(renamed);
    expect(result.current.names).toEqual({ a: 'Renamed', b: 'common.untitled' });
  });

  it('closes the tab at a place by its id, as the tabs are when it is pressed', () => {
    const closeTabs = vi.fn(async () => undefined);
    const input = strip();
    const actions = { ...input.actions, closeTabs };
    const { result, rerender } = renderHook((props: TabStripInput) => useTabStrip(props), { initialProps: { ...input, actions } });
    rerender({ ...input, actions, workflows: [tab('b', ''), tab('a', 'Alpha')] });
    act(() => result.current.props.onClose(0));
    act(() => result.current.props.onCloseMany(['a', 'b']));
    expect(closeTabs.mock.calls).toEqual([[['b']], [['a', 'b']]]);
  });
});


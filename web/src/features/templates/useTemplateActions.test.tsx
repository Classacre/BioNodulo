import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { collabRoom, type CollabRoomSync } from '../../state/collabSession';
import { getRecentWorkflows } from '../../state/recentWorkflows';
import type { TemplateInfo, Workflow } from '../../types';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../../utils/browserStorageScope';
import { buildShareUrl } from '../../utils/workflowShare';
import { workflowDocuments } from '../workflow/documents';
import type { OpenWorkflow } from '../workflow/openWorkflow';
import { useTemplateActions, type TemplateActionsHost } from './useTemplateActions';

const api = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(),
  apiGet: api.apiGet,
}));

const t = ((key: string) => key) as unknown as TFunction;
const owner = {};
const open = (id: string, nodes = 0): OpenWorkflow => ({
  id, name: id, app: 'bionodulo', version: '2.0', groups: [], outputs: {}, parameters: [{ name: 'p', type: 'string' }],
  nodes: Array.from({ length: nodes }, (_, index) => ({ id: `n${index}`, type: 'debug', position: [0, index * 100] as [number, number], params: {} })),
  edges: [],
});
const template: TemplateInfo = { id: 'qc', name: 'QC', filename: 'qc.json', description: '', node_count: 1 } as TemplateInfo;
const templateWorkflow = (): Workflow => ({
  name: 'QC', app: 'bionodulo', version: '2.0', groups: [], outputs: {},
  nodes: [{ id: 'reads', type: 'input_fastq', position: [0, 0], params: {} }], edges: [],
});

function host(patch: Partial<TemplateActionsHost> = {}): TemplateActionsHost {
  const tabs = [open('tab', 1)];
  return {
    editorMode: false, linkReady: false, objectInfo: {},
    workflowsRef: { current: tabs }, activeWorkflowRef: { current: tabs[0] }, dirtyIdsRef: { current: new Set() },
    activeIndex: 0, activeWorkflowId: 'tab', collabSessionActive: false,
    storageScope: LOCAL_BROWSER_STORAGE_SCOPE, storageOwner: owner, storageOwnerRef: { current: owner },
    setWorkflow: vi.fn(), addWorkflow: vi.fn(() => 'new-tab'), setActiveIndex: vi.fn(),
    canvasRef: { current: { frameWorkflow: vi.fn() } }, t,
    ...patch,
  };
}

beforeEach(() => {
  api.apiGet.mockReset().mockImplementation(async () => templateWorkflow());
  localStorage.clear();
});
afterEach(() => {
  collabRoom.current = null;
  window.history.replaceState(null, '', '/');
  vi.restoreAllMocks();
});

describe('opening a template', () => {
  it('opens a new tab on the desktop, fitted, and lists it among the recent workflows', async () => {
    const props = host();
    const { result } = renderHook(() => useTemplateActions(props));

    await act(async () => { expect(await result.current.loadTemplate(template)).toBe(true); });

    expect(props.addWorkflow).toHaveBeenCalledOnce();
    const added = vi.mocked(props.addWorkflow).mock.calls[0][0];
    expect(added.nodes[0].id).toMatch(/^input_fastq_[0-9a-z]{8}$/);
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('new-tab');
    expect(getRecentWorkflows()).toEqual([expect.objectContaining({ id: 'new-tab', source: 'template', filename: 'qc.json' })]);
    expect(props.setWorkflow).not.toHaveBeenCalled();
  });

  it('replaces the content of a blank hosted tab as a whole, one undo step, under the tab\'s id', async () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const blank = open('row');
    const props = host({ editorMode: true, workflowsRef: { current: [blank] }, activeWorkflowRef: { current: blank }, activeWorkflowId: 'row' });
    const { result } = renderHook(() => useTemplateActions(props));

    await act(async () => { await result.current.loadTemplate(template); });

    expect(contentReplaced).toHaveBeenCalledExactlyOnceWith('row');
    const replace = vi.mocked(props.setWorkflow).mock.calls[0];
    expect(replace[0]).toBe(0);
    const replaced = replace[1](blank);
    expect(replaced).toMatchObject({ id: 'row', name: 'QC' });
    // No parameters are kept from what the tab held.
    expect(replaced.parameters).toBeUndefined();
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('row');
  });

  it('opens nothing for a page whose storage owner changed while the template loaded', async () => {
    const props = host({ storageOwnerRef: { current: {} } });
    const { result } = renderHook(() => useTemplateActions(props));
    await act(async () => { await result.current.loadTemplate(template); });
    expect(props.addWorkflow).not.toHaveBeenCalled();
  });
});

describe('importing a workflow', () => {
  it('in a room, replaces the shared tab as a whole, as one undo step, and hands it to the room', async () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow } as unknown as CollabRoomSync;
    const props = host({ collabSessionActive: true });
    const { result } = renderHook(() => useTemplateActions(props));

    act(() => result.current.importWorkflow(templateWorkflow()));

    expect(contentReplaced).toHaveBeenCalledExactlyOnceWith('tab');
    const replaced = vi.mocked(props.setWorkflow).mock.calls[0][1](open('tab', 1));
    expect(replaced).toMatchObject({ id: 'tab', name: 'QC' });
    expect(replaced.parameters).toBeUndefined();
    expect(replaceWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'tab', name: 'QC' }));
    expect(props.addWorkflow).not.toHaveBeenCalled();
  });

  it('takes a #share link out of the address at start and opens its workflow once', async () => {
    window.history.replaceState(null, '', buildShareUrl(templateWorkflow(), '/')!);
    const props = host();
    const { rerender } = renderHook(() => useTemplateActions(props));
    rerender();

    expect(window.location.hash).toBe('');
    expect(props.addWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'QC' }), { distinctName: true });
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('new-tab');
  });
});

describe('the assistant\'s workflow', () => {
  it('replaces the open tab as one undo step', () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const props = host();
    const { result } = renderHook(() => useTemplateActions(props));

    act(() => result.current.applyWorkflow(templateWorkflow()));

    expect(contentReplaced).toHaveBeenCalledExactlyOnceWith('tab');
    expect(vi.mocked(props.setWorkflow).mock.calls[0][1](open('tab'))).toMatchObject({ id: 'tab', name: 'QC' });
  });
});

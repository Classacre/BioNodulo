import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';

const website = vi.hoisted(() => ({
  listCloudWorkflows: vi.fn(), getCloudWorkflow: vi.fn(), createCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { LOCAL_DRAFTS_IMPORTED_KEY, offerLocalDraftImport } from '../features/workflow/importLocalDrafts';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { dismissAllNotifications, dismissNotification, getNotificationsSnapshot } from '../state/notifications';

const OFFER_ID = 'local-workflows-import';

function workflow(id: string, name: string, nodes: Workflow['nodes'] = []): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], groups: [], outputs: {}, parameters: [] };
}

// What a signed-out visitor left in this browser: two real workflows and a blank one.
const STORED = JSON.stringify({
  version: 1, savedAt: '2026-10-01T08:00:00.000Z', activeIndex: 1,
  workflows: [
    workflow('local-1', 'Variant calling', [{ id: 'n1', type: 'input_file', position: [0, 0], params: {} }]),
    workflow('local-blank', 'Untitled'),
    workflow('local-2', 'RNA-seq QC'),
  ],
});

const SIGNED_OUT: CloudConfig = {
  cloudMode: false, editorMode: true, user: null, team: null, plan: null, credits: null,
  accountUrl: null, clerkPublishableKey: null, oauth: null,
};
const SIGNED_IN: CloudConfig = {
  ...SIGNED_OUT, user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
};

function editor(config: CloudConfig | null) {
  const store = createStore();
  store.set(cloudConfigAtom, config);
  const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
  return { store, ...renderHook(() => useWorkflow(), { wrapper }) };
}

const offer = () => getNotificationsSnapshot().find(notification => notification.id === OFFER_ID);

/** What the notification feed does when its action is pressed. */
function pressAction() {
  const shown = offer()!;
  shown.actions[0].onClick(shown.id);
  if (shown.actions[0].dismiss) dismissNotification(shown.id);
}

describe('workflows a signed-out visitor left in the hosted editor', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    dismissAllNotifications();
    vi.stubEnv('VITE_EDITOR_API_BASE', '/api/editor');
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, STORED);
    website.listCloudWorkflows.mockResolvedValue([]);
    website.saveCloudWorkflow.mockResolvedValue({});
    website.createCloudWorkflow.mockImplementation(async (name: string, options: { clientRequestId: string; workflow: Workflow }) => ({
      ...options.workflow, id: `row-${options.clientRequestId}`, name, cloudPending: false, cloudRequestId: undefined,
    }));
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    dismissAllNotifications();
  });

  it('are never opened or rewritten by the hosted editor, and are offered once to the first account that signs in', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const removeItem = vi.spyOn(Storage.prototype, 'removeItem');
    const touchedLocalRecord = () => [...setItem.mock.calls, ...removeItem.mock.calls].some(([key]) => key === LOCAL_WORKFLOWS_KEY);
    try {
      // Boot: /api/config has not answered yet. The stored tabs are not on screen.
      const { result, store, unmount } = editor(null);
      expect(result.current.workflows).toHaveLength(1);
      expect(result.current.activeWorkflow.nodes).toEqual([]);
      expect(result.current.workflows.some(wf => wf.name === 'Variant calling')).toBe(false);
      act(() => store.set(cloudConfigAtom, SIGNED_OUT));
      expect(offer()).toBeUndefined();
      expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(STORED);

      // Sign-in: the two workflows worth keeping are offered; the blank one is not counted.
      act(() => store.set(cloudConfigAtom, SIGNED_IN));
      await waitFor(() => expect(result.current.cloudRestored).toBe(true));
      await waitFor(() => expect(offer()).toBeDefined());
      expect(offer()!.actions.map(action => action.label)).toEqual(['Import 2 workflows saved in this browser']);
      expect(result.current.workflows.some(wf => wf.name === 'Variant calling')).toBe(false);
      expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(STORED);
      expect(localStorage.getItem(LOCAL_DRAFTS_IMPORTED_KEY)).toBeNull();

      // Import: both become drafts of this account and get their rows.
      act(() => pressAction());
      await waitFor(() => expect(website.createCloudWorkflow).toHaveBeenCalledTimes(2));
      expect(website.createCloudWorkflow.mock.calls.map(call => call[0])).toEqual(['Variant calling', 'RNA-seq QC']);
      for (const [, options] of website.createCloudWorkflow.mock.calls) {
        expect(options).toMatchObject({ expectedUserId: 'user-a', expectedTeamId: 'team-a' });
        expect(['local-1', 'local-2']).not.toContain(options.workflow.id);
      }
      await waitFor(() => expect(result.current.workflows.filter(wf => wf.id.startsWith('row-'))).toHaveLength(2));
      expect(result.current.workflows.find(wf => wf.name === 'Variant calling')?.nodes).toHaveLength(1);
      expect(offer()).toBeUndefined();
      expect(localStorage.getItem(LOCAL_DRAFTS_IMPORTED_KEY)).not.toBeNull();
      expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(STORED);
      expect(touchedLocalRecord()).toBe(false);
      unmount();

      // The next visit does not offer again, and still leaves the record alone.
      const next = editor(SIGNED_IN);
      await waitFor(() => expect(next.result.current.cloudRestored).toBe(true));
      expect(offer()).toBeUndefined();
      window.dispatchEvent(new Event('pagehide'));
      next.unmount();
      expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(STORED);
      expect(touchedLocalRecord()).toBe(false);
    } finally {
      setItem.mockRestore();
      removeItem.mockRestore();
    }
  });

  it('are not offered again after the offer was dismissed', async () => {
    const first = editor(SIGNED_IN);
    await waitFor(() => expect(offer()).toBeDefined());
    act(() => dismissNotification(OFFER_ID));
    expect(localStorage.getItem(LOCAL_DRAFTS_IMPORTED_KEY)).not.toBeNull();
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
    first.unmount();

    const second = editor(SIGNED_IN);
    await waitFor(() => expect(second.result.current.cloudRestored).toBe(true));
    expect(offer()).toBeUndefined();
    expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(STORED);
  });

  it('are not offered while nobody is signed in, or when none is worth keeping', async () => {
    const signedOut = editor(SIGNED_OUT);
    await act(async () => { await Promise.resolve(); });
    expect(offer()).toBeUndefined();
    signedOut.unmount();

    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [workflow('blank', 'Untitled')], activeIndex: 0 }));
    const importWorkflow = vi.fn();
    expect(offerLocalDraftImport(importWorkflow)).toBe(false);
    expect(offer()).toBeUndefined();
    expect(localStorage.getItem(LOCAL_DRAFTS_IMPORTED_KEY)).toBeNull();
  });
});

describe('a desktop or self-hosted editor', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    dismissAllNotifications();
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, STORED);
    website.listCloudWorkflows.mockResolvedValue([]);
  });

  it('opens its stored workflows itself and never offers to import them', async () => {
    expect(offerLocalDraftImport(vi.fn())).toBe(false);
    const local = editor({ ...SIGNED_OUT, editorMode: false });
    expect(local.result.current.workflows.map(wf => wf.name)).toEqual(['Variant calling', 'Untitled', 'RNA-seq QC']);
    expect(local.result.current.activeIndex).toBe(1);
    await act(async () => { await Promise.resolve(); });
    expect(offer()).toBeUndefined();
    local.unmount();

    // A build that learns from its backend that it is a cloud editor does not offer either.
    const cloud = editor(SIGNED_IN);
    await waitFor(() => expect(cloud.result.current.cloudRestored).toBe(true));
    expect(offer()).toBeUndefined();
    expect(localStorage.getItem(LOCAL_DRAFTS_IMPORTED_KEY)).toBeNull();
  });
});

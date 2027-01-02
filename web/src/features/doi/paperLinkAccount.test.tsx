import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore, useAtomValue } from 'jotai';
import type { ReactNode } from 'react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, Workflow } from '../../types';

// The paper link with the real tabs, save queue and flow: the session of a
// signed-in person is renewed while the question about the credits is open.

const website = vi.hoisted(() => ({
  listCloudWorkflows: vi.fn(), getCloudWorkflow: vi.fn(), createCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
const question = vi.hoisted(() => ({ agreeToPaperCost: vi.fn(), agreeToUploadCost: vi.fn() }));
vi.mock('../../api/website', async importOriginal => ({ ...(await importOriginal<typeof import('../../api/website')>()), ...website }));
vi.mock('../../doi/paperCost', () => question);
vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

import { useTabsNow } from '../../app/useTabsNow';
import { useWorkflow } from '../../hooks/workflow/useWorkflow';
import { rowToWorkflow, workflowDefinition } from '../../api/website';
import { cloudConfigAtom, type CloudConfig } from '../../state/appAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import './followDoiLink';
import { useDoiFlow } from './useDoiFlow';

const NOBODY = { editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey: 'pk', oauth: null } as CloudConfig;
const ACCOUNT = { ...NOBODY, user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' } } as CloudConfig;
const CATALOGUE = { fastqc: { name: 'fastqc', display_name: 'FastQC', category: 'qc', input: { required: {} }, output: [], output_name: [] } } as unknown as ObjectInfo;

interface Row { id: string; name: string; description: string | null; definition: { nodes: unknown[] }; updatedAt: string }
const rows = new Map<string, Row>();
let clock = 0;
const row = (wf: Workflow, id: string): Row => ({
  id, name: wf.name, description: null, definition: JSON.parse(JSON.stringify(workflowDefinition(wf))) as Row['definition'],
  updatedAt: new Date(Date.UTC(2026, 11, 1) + (clock += 1000)).toISOString(),
});
const read = (id: string) => rowToWorkflow(structuredClone(rows.get(id)!) as never);

beforeEach(() => {
  vi.clearAllMocks();
  dismissAllNotifications();
  localStorage.clear();
  rows.clear();
  website.listCloudWorkflows.mockImplementation(async () => [...rows.values()].map(({ id, name }) => ({ id, name })));
  website.getCloudWorkflow.mockImplementation(async (id: string) => read(id));
  website.createCloudWorkflow.mockImplementation(async (name: string, options: { workflow?: Workflow }) => {
    const id = `row-${rows.size + 1}`;
    rows.set(id, row({ ...(options.workflow ?? { nodes: [], edges: [] }), name } as Workflow, id));
    return read(id);
  });
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow) => {
    rows.set(wf.id!, row(wf, wf.id!));
    return structuredClone(rows.get(wf.id!)!);
  });
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ result: {
    summary: 's', bioinformaticsRelevant: true, paper: { title: 'The Paper' },
    workflowSuggestion: { recommendedNodes: [{ name: 'FastQC', nodeType: 'fastqc', category: 'qc', reason: 'r' }], suggestedConnections: [] },
  } })));
  window.history.replaceState(null, '', '/?doi=10.1/x');
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

describe('a question that is open while the session is renewed', () => {
  it.each([
    ['before the answer', async (renew: () => Promise<void>, answer: () => void) => { await renew(); answer(); }],
    ['at the moment of the answer', async (renew: () => Promise<void>, answer: () => void) => { const renewed = renew(); answer(); await renewed; }],
  ])('ends in one workflow that is saved (%s)', async (_when, play) => {
    const store = createStore();
    store.set(cloudConfigAtom, ACCOUNT);
    let agree!: (terms: object) => void;
    question.agreeToPaperCost.mockImplementation(() => new Promise(resolve => { agree = resolve; }));
    const t = ((key: string) => key) as unknown as TFunction;
    const { result, unmount } = renderHook(() => {
      const tabs = useWorkflow();
      const cloudConfig = useAtomValue(cloudConfigAtom);
      const { workflowsRef } = useTabsNow(tabs.workflows, tabs.activeIndex, tabs.dirtyIds);
      useDoiFlow({
        editorMode: true, configResolved: true, catalogueLoaded: true, cloudRestored: tabs.cloudRestored, objectInfo: CATALOGUE,
        signedIn: Boolean(cloudConfig?.user), cloudConfig, workflowsRef, addWorkflow: tabs.addWorkflow, addCloudWorkflow: tabs.addCloudWorkflow,
        setWorkflow: tabs.setWorkflow, updateWorkflow: tabs.updateWorkflow, saveCloudWorkflowNow: tabs.saveCloudWorkflowNow,
        canvasRef: { current: null }, t,
      });
      return tabs;
    }, { wrapper: ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider> });
    await waitFor(() => expect(question.agreeToPaperCost).toHaveBeenCalled());

    await play(async () => {
      act(() => store.set(cloudConfigAtom, NOBODY));
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
      act(() => store.set(cloudConfigAtom, ACCOUNT));
      await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    }, () => agree({ private: true }));

    await waitFor(() => expect(getNotificationsSnapshot().map(item => item.title)).toContain('doiFlow.doneTitle'), { timeout: 10_000 });
    expect(getNotificationsSnapshot().map(item => item.title)).not.toContain('doiFlow.saveFailedTitle');
    expect(website.createCloudWorkflow).toHaveBeenCalledOnce();
    expect([...rows.values()].map(({ name, definition }) => [name, definition.nodes.length])).toEqual([['The Paper', 2]]);
    unmount();
  }, 20_000);
});

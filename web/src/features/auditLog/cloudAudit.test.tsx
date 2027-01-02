// What the website's audit log is told by the hosted editor as a whole: of a
// live session, of an older row, and of the copy that gets out of a conflict.
import { act, renderHook } from '@testing-library/react';
import { createStore, Provider } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), listCloudWorkflows: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
vi.mock('../../api/website', async importOriginal => ({ ...(await importOriginal<object>()), ...website }));
vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

import { rowToWorkflow, WebsiteApiError, workflowDefinition } from '../../api/website';
import { useWorkflow } from '../../hooks/workflow/useWorkflow';
import { cloudConfigAtom } from '../../state/appAtoms';
import { writeOpenWorkflows } from '../../state/openWorkflows';
import type { Workflow, WorkflowNode } from '../../types';
import { setOlderInputs } from '../workflow/openWorkflow';
import { saveMarks } from './saveMarks';
import '../../i18n';

const node = (id: string, params = {}): WorkflowNode => ({ id, type: 'fastqc', position: [0, 0], params });
const document = (...nodes: WorkflowNode[]): Workflow => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Mine', description: '', nodes, edges: [], outputs: {}, parameters: [] });
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const saved = async () => {
  await pass(1200);
  await vi.dynamicImportSettled();
  await pass(1);
};
const told = () => website.saveCloudWorkflow.mock.calls.map(([, context]) => Object.keys(context.audit ?? {}).join());

/** The hosted editor with a row that holds this definition, as the website stores it. */
async function editor(definition: object) {
  let clock = Date.parse('2027-01-01T10:00:00.000Z');
  const next = () => new Date(clock += 1000).toISOString();
  const row = { id: 'wf', name: 'Mine', description: null, definition: JSON.parse(JSON.stringify(definition)), updatedAt: next() };
  website.listCloudWorkflows.mockResolvedValue([{ id: 'wf', name: 'Mine', description: null }]);
  website.getCloudWorkflow.mockImplementation(async () => rowToWorkflow(structuredClone(row)));
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow) => {
    Object.assign(row, { name: wf.name, definition: JSON.parse(JSON.stringify(workflowDefinition(wf))), updatedAt: next() });
    return structuredClone(row);
  });
  website.createCloudWorkflow.mockImplementation(async (name: string) => rowToWorkflow({ ...structuredClone(row), id: 'copy', name }));
  writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
  const store = createStore();
  store.set(cloudConfigAtom, { editorMode: true, user: { id: 'user-a', name: 'A' }, team: { id: 'team-a', name: 'A' } } as never);
  const { result } = renderHook(() => useWorkflow(), {
    wrapper: ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>,
  });
  await pass(100);
  expect(result.current.activeWorkflow.id).toBe('wf');
  return {
    tabs: result, row, next,
    edit: (...nodes: WorkflowNode[]) => act(() => result.current.editWorkflow(0, { nodes: [...result.current.activeWorkflow.nodes, ...nodes] })),
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  localStorage.clear();
});
afterEach(() => {
  setOlderInputs(workflow => workflow);
  vi.useRealTimers();
});

describe('the hosted editor', () => {
  it('says which save holds what others in a live session did, and only that one', async () => {
    const { tabs, edit } = await editor(workflowDefinition(document(node('a'))));
    const fromRoom = (...nodes: WorkflowNode[]) => act(() => {
      tabs.current.updateWorkflowFromRoom('wf', tab => ({ nodes: [...tab.nodes, ...nodes] }));
    });
    // The room hands the tab its own content when it connects.
    fromRoom();
    edit(node('mine'));
    await saved();
    fromRoom(node('theirs'));
    edit(node('mine-too'));
    await saved();
    fromRoom();
    edit(node('later'));
    await saved();
    expect(told()).toEqual(['', 'others', '']);
  });

  it('says that it brought a row up to date, also when it learns only later what an input is called now', async () => {
    const { tabs, edit } = await editor(workflowDefinition(document(node('a', { strandness: '2' }))));
    setOlderInputs(workflow => {
      const nodes = workflow.nodes.map(item => ('strandness' in (item.params ?? {}) ? { ...item, params: { strand_specificity: '2' } } : item));
      return nodes.some((item, index) => item !== workflow.nodes[index]) ? { ...workflow, nodes } : workflow;
    });
    act(() => tabs.current.normalizeAgain());
    expect(tabs.current.activeWorkflow.nodes[0].params).toEqual({ strand_specificity: '2' });
    edit(node('mine'));
    await saved();
    edit(node('later'));
    await saved();
    expect(told()).toEqual(['converted', '']);
  });

  it('marks the copy of a tab in conflict that holds the assistant\'s change', async () => {
    const { tabs, edit, row, next } = await editor(workflowDefinition(document(node('a'))));
    website.saveCloudWorkflow.mockRejectedValue(new WebsiteApiError('changed', 409));
    Object.assign(row, { definition: JSON.parse(JSON.stringify(workflowDefinition(document(node('theirs'))))), updatedAt: next() });
    saveMarks.note('wf', 'assistant');
    edit(node('made'));
    await saved();
    expect(tabs.current.cloudSaveStates.wf).toMatchObject({ conflict: true });
    await act(async () => { await tabs.current.saveAsCopy('wf'); });
    expect(website.createCloudWorkflow.mock.calls[0][1]).toMatchObject({ audit: { assistant: true } });
  });
});

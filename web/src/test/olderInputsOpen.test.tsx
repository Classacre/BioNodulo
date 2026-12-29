// A workflow saved with a field its step no longer has, opened in the editor:
// what the person sees, what is stored, and that the default they choose stays.

import { act, renderHook, waitFor } from '@testing-library/react';
import { createStore, Provider } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';

const queue = vi.hoisted(() => ({ opened: vi.fn() }));
vi.mock('../hooks/workflow/useQueueMode', async importOriginal => ({
  ...(await importOriginal<typeof import('../hooks/workflow/useQueueMode')>()), queueContentOpened: queue.opened,
}));

import { learnOlderInputs } from '../features/workflow/olderInputs';
import { loadLocalWorkflows, LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { setOlderInputs } from '../features/workflow/openWorkflow';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';

const strands = { 0: 'Unstranded', 1: 'Forward stranded', 2: 'Reversely stranded' };
const catalogue: ObjectInfo = normalizeObjectInfo({
  featurecounts: {
    name: 'featurecounts', display_name: 'featureCounts', category: 'rna_seq', output: [], output_name: [],
    input: { required: {}, optional: { strand_specificity: ['STRING', { default: '0', options: ['0', '1', '2'], option_labels: strands }] }, hidden: {} },
    older_inputs: { strandness: { now: 'strand_specificity', default: '0' } },
  },
});
const count = (params: Record<string, unknown>): WorkflowNode => ({ id: 'count', type: 'featurecounts', position: [0, 0], params });
const saved = (params: Record<string, unknown>): Workflow => ({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Counts', description: '', outputs: {}, parameters: [], nodes: [count(params)], edges: [],
});
const editor = () => renderHook(() => useWorkflow(), {
  wrapper: ({ children }: { children: ReactNode }) => <Provider store={createStore()}>{children}</Provider>,
}).result;
type Editor = ReturnType<typeof editor>;
const learn = (result: Editor) => act(() => { learnOlderInputs(catalogue, result.current.normalizeAgain); });
const params = (result: Editor) => result.current.activeWorkflow.nodes[0].params;
const told = () => getNotificationsSnapshot().map(({ title, message }) => ({ title, message }));

beforeEach(() => {
  localStorage.clear();
  queue.opened.mockClear();
  dismissAllNotifications();
});
afterEach(async () => {
  setOlderInputs(workflow => workflow);
  await setLanguage('en');
});

describe('a tab this browser kept', () => {
  const open = (held: Record<string, unknown>) => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [saved(held)], activeIndex: 0 }));
    return editor();
  };

  it('shows the older value in the field that is there, and is no edit', async () => {
    const result = open({ strand_specificity: '0', strandness: '2' });
    learn(result);
    expect(params(result)).toEqual({ strand_specificity: '2' });
    expect(result.current.dirtyIds.size).toBe(0);
    expect(queue.opened).toHaveBeenCalledWith('wf');
    await waitFor(() => expect(told()).toEqual([{
      title: '1 setting of "Counts" had two values',
      message: 'featureCounts, Strand specificity: Reversely stranded (2) counts, not Unstranded (0). '
        + 'The second field is gone: change the value on the step if you meant the other one.',
    }]));
  });

  it('keeps the default the person chooses, also when it is stored and opened again', async () => {
    const result = open({ strand_specificity: '0', strandness: '2' });
    learn(result);
    act(() => { result.current.editWorkflow(0, { nodes: [count({ ...params(result), strand_specificity: '0' })] }); });
    expect(params(result)).toEqual({ strand_specificity: '0' });
    await waitFor(() => expect(loadLocalWorkflows()?.workflows[0].nodes[0].params).toEqual({ strand_specificity: '0' }), { timeout: 4000 });
    const again = editor();
    learn(again);
    expect(params(again)).toEqual({ strand_specificity: '0' });
  });

  it('says nothing where the workflow held one value', async () => {
    const result = open({ strandness: '2' });
    learn(result);
    expect(params(result)).toEqual({ strand_specificity: '2' });
    await act(async () => { await Promise.resolve(); });
    expect(told()).toEqual([]);
  });

  it('is left as it is when nothing stands under an older name', () => {
    const result = open({ strand_specificity: '2', strandness: '0' });
    const before = result.current.workflows;
    learn(result);
    expect(result.current.workflows).toBe(before);
    expect(queue.opened).not.toHaveBeenCalled();
  });
});

it('settles what comes in later: a file, and a value written under the older name', async () => {
  const result = editor();
  learn(result);
  act(() => { result.current.addWorkflow(saved({ strand_specificity: '1', strandness: '2' })); });
  expect(params(result)).toEqual({ strand_specificity: '1' });
  await waitFor(() => expect(told()[0]?.message).toContain('Forward stranded (1) counts, not Reversely stranded (2)'));
  act(() => { result.current.setWorkflow(result.current.activeIndex, wf => ({ ...wf, nodes: [count({ strand_specificity: '0', strandness: '2' })] })); });
  expect(params(result)).toEqual({ strand_specificity: '2' });
});

it('speaks Spanish too', async () => {
  await setLanguage('es');
  const result = editor();
  learn(result);
  act(() => { result.current.addWorkflow(saved({ strand_specificity: '1', strandness: '2' })); });
  await waitFor(() => expect(told()[0]?.title).toBe('1 ajuste de "Counts" tenía dos valores'));
});

it('names a password that had two values without saying either', async () => {
  const { tellOfTwoValues } = await import('../features/workflow/olderInputsNotice');
  const info: ObjectInfo = { mail: {
    id: 'mail', display_name: 'Mail', category: 'io', input_types: { optional: { password: { type: 'STRING', password: true } } },
  } };
  tellOfTwoValues('wf', 'Counts', [
    { node: { id: 'm', type: 'mail', position: [0, 0], params: {} }, input: 'password', counts: 'hunter2', other: 'swordfish' },
  ], info);
  const text = JSON.stringify(told());
  expect(text).toContain('Password');
  expect(text).not.toMatch(/hunter2|swordfish/);
});

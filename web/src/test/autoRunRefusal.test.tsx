import { act, renderHook } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { queueModeAtom, useQueueMode } from '../hooks/workflow/useQueueMode';
import i18n from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot, toast } from '../state/notifications';
import { runSubmittingAtom } from '../state/runAtoms';
import type { ObjectInfo, Workflow } from '../types';

// A run that the queue mode "change" starts after an edit and that is refused
// after an awaited step is not tried again until the next edit: one validate
// and one resolve request per edit, however long the workflow stays as it is.

const store = getDefaultStore();

const workflow = (value: string): Workflow => ({
  id: 'wf-auto', version: '2.0', app: 'bionodulo', name: 'Auto', description: '', groups: [], outputs: {},
  nodes: [
    { id: 'text', type: 'string_primitive', position: [0, 0], params: { value } },
    { id: 'show', type: 'text_preview', position: [300, 0], params: {} },
  ],
  edges: [],
});

function useAutoRun(content: string, host: RunSubmissionHost, objectInfo: ObjectInfo) {
  const submitting = useAtomValue(runSubmittingAtom);
  const open = workflow(content);
  return useQueueMode({
    contentKey: content,
    submitting,
    activeNodes: open.nodes,
    latestRun: undefined,
    activeWorkflowId: open.id,
    triggerRun: () => submitWorkflowRun({ workflow: open, mode: 'local', trigger: 'auto' }, { ...host, objectInfo }),
  });
}

function countingHost() {
  const validate = vi.fn(async () => ({ valid: true, errors: [] }));
  // The dependency check itself fails: the run is refused after it.
  const resolve = vi.fn(async () => null);
  const submit = vi.fn();
  const host = {
    editorMode: false, objectInfo: {}, validate, resolve, submit,
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  } as unknown as RunSubmissionHost;
  return { host, validate, resolve, submit };
}

// Error messages close on their own after a while: they are counted as they are raised.
const errorToasts = () => vi.mocked(toast.error).mock.calls.filter(([title]) => title === i18n.t('resolveReport.checkFailed')).length;

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(toast, 'error');
  store.set(queueModeAtom, 'change');
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  store.set(queueModeAtom, 'manual');
  localStorage.clear();
  dismissAllNotifications();
  store.set(runSubmittingAtom, false);
});

describe('a refused automatic run', () => {
  it('sends one validate and one resolve request per edit, not one every couple of seconds', async () => {
    const { host, validate, resolve, submit } = countingHost();
    const view = renderHook(({ content }) => useAutoRun(content, host, {}), { initialProps: { content: 'opened' } });
    view.rerender({ content: 'edit 1' });
    await wait(60_000);
    expect(validate).toHaveBeenCalledTimes(1);
    expect(resolve).toHaveBeenCalledTimes(1);
    expect(errorToasts()).toBe(1);
    expect(submit).not.toHaveBeenCalled();

    // The next edit is tried once more.
    view.rerender({ content: 'edit 2' });
    await wait(60_000);
    expect(validate).toHaveBeenCalledTimes(2);
    expect(resolve).toHaveBeenCalledTimes(2);
    expect(errorToasts()).toBe(2);
    expect(submit).not.toHaveBeenCalled();
    view.unmount();
  });

  it('is refused once at a blocker, before anything is asked of the engine', async () => {
    const { host, validate, resolve, submit } = countingHost();
    const objectInfo = {
      string_primitive: { id: 'string_primitive', display_name: 'String', category: 'utility', input_types: { required: {} } },
      text_preview: {
        id: 'text_preview', display_name: 'Text Preview', category: 'utility',
        input_types: { required: { text: { type: 'TEXT_FILE' } } },
      },
    } as unknown as ObjectInfo;
    const submitting: boolean[] = [];
    const stop = store.sub(runSubmittingAtom, () => { submitting.push(store.get(runSubmittingAtom)); });
    const view = renderHook(({ content }) => useAutoRun(content, host, objectInfo), { initialProps: { content: 'opened' } });
    view.rerender({ content: 'edit 1' });
    await wait(60_000);
    stop();
    // One attempt (in, out), no request, no message.
    expect(submitting).toEqual([true, false]);
    expect(validate).not.toHaveBeenCalled();
    expect(resolve).not.toHaveBeenCalled();
    expect(submit).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot()).toEqual([]);
    view.unmount();
  });
});

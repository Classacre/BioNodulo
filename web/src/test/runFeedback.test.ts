import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../i18n';
import {
  createRunFeedback,
  FINISHED_TOAST_MS,
  PROGRESS_DELAY_MS,
  runToastId,
  type RunFeedback,
} from '../features/runFeedback/runFeedback';
import type { NotificationOptions } from '../state/notifications';
import type { RunRecord } from '../types';

interface Toast extends NotificationOptions { id: string }

/** A toast service that keeps one record per id, like the real one. */
function toastBox() {
  const shown = new Map<string, Toast>();
  const history: Toast[] = [];
  return {
    shown,
    history,
    service: {
      notify: (options: NotificationOptions) => {
        const toast = { ...options, id: options.id! };
        shown.set(toast.id, toast);
        history.push(toast);
        return toast.id;
      },
      update: (id: string, patch: Partial<NotificationOptions>) => {
        const current = shown.get(id);
        if (!current) return;
        const next = { ...current, ...patch, id };
        shown.set(id, next);
        history.push(next);
      },
      dismiss: (id: string) => { shown.delete(id); },
      isShown: (id: string) => shown.has(id),
    },
  };
}

let now = 0;
let box: ReturnType<typeof toastBox>;
let runs: RunRecord[];
let copied: string[];
let feedback: RunFeedback;

function record(patch: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return { workflow_name: 'Workflow', status: 'pending', node_statuses: [], node_outputs: {},
    execution_plan: [], previews: {}, artifacts: {}, ...patch };
}

beforeEach(async () => {
  await i18n.changeLanguage('en');
  vi.useFakeTimers();
  now = 1_000_000;
  box = toastBox();
  runs = [];
  copied = [];
  feedback = createRunFeedback({
    t: () => i18n.t.bind(i18n) as TFunction,
    now: () => now,
    setTimer: (callback, ms) => setTimeout(callback, ms),
    clearTimer: handle => clearTimeout(handle as ReturnType<typeof setTimeout>),
    toasts: box.service,
    runs: () => runs,
    copy: text => { copied.push(text); },
  });
  feedback.setHost({
    nodeTitle: nodeId => ({ math: 'Math', upper: 'String Operations' } as Record<string, string>)[nodeId],
    showNode: vi.fn(),
    showResults: vi.fn(),
  });
});

afterEach(() => {
  feedback.reset();
  vi.useRealTimers();
});

const event = (type: string, payload: Record<string, unknown>) => feedback.onRunEvent(type, payload);

function advance(ms: number) {
  now += ms;
  vi.advanceTimersByTime(ms);
}

describe('one message per run', () => {
  it('ends as failed when the failure arrives before the late HTTP queued', () => {
    event('queue_submit', { run_id: 'r1' });
    event('queue_start', { run_id: 'r1' });
    event('node_start', { run_id: 'r1', node_id: 'math', node_type: 'math', progress: '1/1' });
    event('node_error', { run_id: 'r1', node_id: 'math', error: 'Execution failed for math: Division by zero\nTraceback ...' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    feedback.onSubmitted('r1', 'Calc');
    advance(PROGRESS_DELAY_MS * 2);

    expect([...box.shown.values()]).toHaveLength(1);
    // The late response only names the run; the toast stays a failure.
    expect(box.shown.get(runToastId('r1'))).toMatchObject({ tone: 'error', title: 'Math failed: Division by zero', duration: 0, message: 'Calc' });
    expect(feedback.phaseOf('r1')).toBe('failed');
    expect(box.history.some(toast => toast.tone === 'success')).toBe(false);
  });

  it('ends as failed when the HTTP queued arrives first', () => {
    feedback.onSubmitted('r1', 'Calc');
    event('queue_start', { run_id: 'r1' });
    event('node_error', { run_id: 'r1', node_id: 'math', error: 'Execution failed for math: Division by zero' });
    event('queue_error', { run_id: 'r1', error: 'Workflow failed' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    feedback.onSubmitted('r1', 'Calc');
    event('queue_submit', { run_id: 'r1' });
    advance(PROGRESS_DELAY_MS * 2);

    expect(box.history).toHaveLength(1);
    const toast = box.shown.get(runToastId('r1'))!;
    expect(toast).toMatchObject({ tone: 'error', title: 'Math failed: Division by zero', message: 'Calc' });
    expect(toast.actions?.map(action => action.label)).toEqual(['Show node', 'Copy error']);
    toast.actions![1].onClick(toast.id);
    expect(copied).toEqual(['Division by zero']);
  });

  it('finishes a short run with one "Finished in" toast and no progress toast', () => {
    feedback.onSubmitted('r1', 'Strings');
    event('queue_start', { run_id: 'r1' });
    advance(400);
    event('queue_finish', { run_id: 'r1', status: 'completed' });
    advance(PROGRESS_DELAY_MS);

    expect(box.history).toHaveLength(1);
    expect(box.history[0]).toMatchObject({
      id: 'run:r1', tone: 'success', title: 'Finished in 0.4 s', message: 'Strings', duration: FINISHED_TOAST_MS,
    });
    expect(box.history[0].actions?.map(action => action.label)).toEqual(['Show results']);
  });

  it('shows progress after 1.5 s and turns the same toast into the outcome', () => {
    feedback.onSubmitted('r1', 'QC');
    event('queue_start', { run_id: 'r1' });
    event('node_start', { run_id: 'r1', node_id: 'math', node_type: 'math', progress: '3/12' });
    advance(PROGRESS_DELAY_MS - 1);
    expect(box.shown.size).toBe(0);
    advance(1);
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'loading', title: 'Running QC · 3 of 12 · Math' });

    event('node_start', { run_id: 'r1', node_id: 'other', node_type: 'fastqc', progress: '4/12' });
    expect(box.shown.get('run:r1')?.title).toBe('Running QC · 4 of 12 · fastqc');

    advance(10_500);
    event('queue_finish', { run_id: 'r1', status: 'completed' });
    expect(box.shown.size).toBe(1);
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'success', title: 'Finished in 12 s' });
  });

  it('does not bring back a progress toast the person dismissed, but does report the outcome', () => {
    feedback.onSubmitted('r1', 'QC');
    event('queue_start', { run_id: 'r1' });
    advance(PROGRESS_DELAY_MS);
    box.service.dismiss('run:r1');
    event('node_start', { run_id: 'r1', node_id: 'math', progress: '2/3' });
    expect(box.shown.size).toBe(0);
    event('queue_finish', { run_id: 'r1', status: 'cancelled' });
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'info', title: 'Run cancelled' });
  });

  it('says how many runs are ahead of a queued run', () => {
    runs = [
      record({ run_id: 'r2', status: 'pending' }),
      record({ run_id: 'r1', status: 'running' }),
      record({ run_id: 'r0', status: 'pending' }),
    ];
    feedback.onSubmitted('r2', 'Second');
    event('queue_submit', { run_id: 'r2' });
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.get('run:r2')).toMatchObject({ tone: 'info', title: 'Queued (2 ahead)' });

    event('queue_start', { run_id: 'r2' });
    expect(box.shown.get('run:r2')).toMatchObject({ tone: 'loading', title: 'Running Second' });
  });

  it('ends a cleared queued run quietly, and ignores its late events', () => {
    runs = [
      record({ run_id: 'r2', status: 'pending' }),
      record({ run_id: 'r1', status: 'running' }),
    ];
    feedback.onSubmitted('r1', 'First');
    feedback.onSubmitted('r2', 'Second');
    event('queue_start', { run_id: 'r1' });
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.get('run:r2')).toMatchObject({ tone: 'info', title: 'Queued (1 ahead)', duration: 0 });

    const before = box.history.length;
    feedback.onCleared(['r2']);
    expect(box.shown.has('run:r2')).toBe(false);
    expect(feedback.phaseOf('r2')).toBe('cancelled');
    // The running run is not part of the cleared queue.
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'loading' });

    event('queue_start', { run_id: 'r2' });
    event('node_start', { run_id: 'r2', node_id: 'math', progress: '1/2' });
    advance(PROGRESS_DELAY_MS);
    event('queue_finish', { run_id: 'r2', status: 'cancelled' });
    expect(box.shown.has('run:r2')).toBe(false);
    expect(box.history.slice(before).filter(toast => toast.id === 'run:r2')).toEqual([]);
  });

  it('stops the progress timer of a cleared run that had no toast yet', () => {
    runs = [record({ run_id: 'r1', status: 'pending' })];
    feedback.onSubmitted('r1', 'Calc');
    advance(PROGRESS_DELAY_MS - 1);
    feedback.onCleared(['r1']);
    advance(PROGRESS_DELAY_MS);
    expect(box.history).toEqual([]);
  });

  it('reports a failure of a run it never saw start, but not a finish', () => {
    event('queue_finish', { run_id: 'other', status: 'completed' });
    expect(box.shown.size).toBe(0);
    event('queue_error', { run_id: 'broken', error: 'Executor crashed\nat line 3' });
    expect(box.shown.get('run:broken')).toMatchObject({ tone: 'error', title: 'Workflow failed: Executor crashed' });
  });

  it('names the failed node once the stored run is reconciled', () => {
    feedback.onSubmitted('r1', 'Calc');
    event('queue_error', { run_id: 'r1', error: 'Workflow failed' });
    expect(box.shown.get('run:r1')?.title).toBe('Calc failed: Workflow failed');
    runs = [record({ run_id: 'r1', status: 'error', node_statuses: [
      { node_id: 'upper', status: 'completed' },
      { node_id: 'math', status: 'error', error: 'Execution failed for math: Division by zero' },
    ] })];
    feedback.onSnapshot('r1');
    expect(box.shown.get('run:r1')?.title).toBe('Math failed: Division by zero');
    expect(box.shown.size).toBe(1);
  });

  it('records a cancel from the editor once, whatever the socket says next', () => {
    feedback.onSubmitted('r1', 'Calc');
    feedback.onCancelled('r1');
    event('queue_cancel', { run_id: 'r1' });
    event('queue_finish', { run_id: 'r1', status: 'cancelled' });
    expect(box.history).toHaveLength(1);
    expect(box.history[0]).toMatchObject({ tone: 'info', title: 'Run cancelled', message: 'Calc' });
  });
});

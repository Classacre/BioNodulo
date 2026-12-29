import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import {
  createRunFeedback,
  dryRunSummary,
  FINISHED_TOAST_MS,
  PROGRESS_DELAY_MS,
  runToastId,
  type RunFeedback,
} from '../features/runFeedback/runFeedback';
import {
  dismissAllNotifications,
  dismissNotification,
  getNotificationsSnapshot,
  notify,
  updateNotification,
  type NotificationOptions,
} from '../state/notifications';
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
let showConsole: ReturnType<typeof vi.fn>;
/** Runs this person started that reach this editor without its own submit response (another window, a reload). */
let own: Set<string>;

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
  showConsole = vi.fn();
  own = new Set();
  feedback = createRunFeedback({
    t: () => i18n.t.bind(i18n) as TFunction,
    now: () => now,
    setTimer: (callback, ms) => setTimeout(callback, ms),
    clearTimer: handle => clearTimeout(handle as ReturnType<typeof setTimeout>),
    toasts: box.service,
    runs: () => runs,
    isOwn: runId => own.has(runId),
    copy: text => { copied.push(text); },
  });
  feedback.setHost({
    nodeTitle: nodeId => ({ math: 'Math', upper: 'String Operations' } as Record<string, string>)[nodeId],
    showNode: vi.fn(),
    showResults: vi.fn(),
    showConsole,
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
    expect(toast.actions?.map(action => action.label)).toEqual(['Show node', 'Show log', 'Copy error']);
    // Show log opens the console under the canvas and closes the message; the others leave it.
    expect(toast.actions?.map(action => Boolean(action.dismiss))).toEqual([false, true, false]);
    toast.actions![1].onClick(toast.id);
    expect(showConsole).toHaveBeenCalledWith('r1', 'math');
    toast.actions![2].onClick(toast.id);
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

  it('reports a failure of an own run it never saw start, but not a finish', () => {
    own.add('other').add('broken');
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

  it('tells a Stop of several runs in one message, while a run that fails meanwhile still says so', () => {
    for (const runId of ['r1', 'r2', 'r3']) feedback.onSubmitted(runId, 'Calc');
    advance(PROGRESS_DELAY_MS);
    expect([...box.shown.keys()].sort()).toEqual(['run:r1', 'run:r2', 'run:r3']);
    const done = feedback.stopMany(['r1', 'r2', 'r3']);
    event('queue_cancel', { run_id: 'r1' });
    event('queue_error', { run_id: 'r3', error: 'Disk full' });
    expect(feedback.phaseOf('r1')).toBe('cancelled');
    expect(box.shown.has('run:r1')).toBe(false);
    expect(box.shown.get('run:r3')).toMatchObject({ tone: 'error' });

    done([{ runId: 'r1', name: 'Calc' }, { runId: 'r2', name: 'Calc' }]);

    expect(feedback.phaseOf('r2')).toBe('cancelled');
    expect(box.shown.has('run:r2')).toBe(false);
    expect(box.shown.get('runs:cancelled')).toMatchObject({ tone: 'info', title: '2 runs cancelled', message: 'Calc' });
    expect(box.history.filter(toast => toast.title === 'Run cancelled')).toEqual([]);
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

describe('a run someone else started', () => {
  it('gets no progress toast and no outcome, but is followed to its end', () => {
    runs = [record({ run_id: 'theirs', status: 'running' })];
    event('queue_submit', { run_id: 'theirs' });
    event('queue_start', { run_id: 'theirs' });
    event('node_start', { run_id: 'theirs', node_id: 'math', node_type: 'math', progress: '1/2' });
    advance(PROGRESS_DELAY_MS * 2);
    expect(feedback.phaseOf('theirs')).toBe('running');
    event('node_error', { run_id: 'theirs', node_id: 'math', error: 'Division by zero' });
    event('queue_finish', { run_id: 'theirs', status: 'failed' });
    event('queue_finish', { run_id: 'done', status: 'completed' });
    event('queue_cancel', { run_id: 'stopped' });

    expect(feedback.phaseOf('theirs')).toBe('failed');
    expect(box.history).toEqual([]);
    expect(feedback.unfinishedRunIds()).toEqual([]);
  });

  it('gets its outcome once a late submit response says this editor started it', () => {
    event('queue_start', { run_id: 'r1' });
    event('queue_finish', { run_id: 'r1', status: 'completed' });
    expect(box.history).toEqual([]);
    feedback.onSubmitted('r1', 'Strings');
    expect(box.history).toHaveLength(1);
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'success', message: 'Strings' });
    // Said once: the response repeated adds nothing.
    feedback.onSubmitted('r1', 'Strings');
    expect(box.history).toHaveLength(1);
  });

  it('is announced as cancelled when the person cancels it here', () => {
    event('queue_start', { run_id: 'theirs' });
    feedback.onCancelled('theirs', 'Their workflow');
    expect(box.history).toEqual([expect.objectContaining({ tone: 'info', title: 'Run cancelled', message: 'Their workflow' })]);
  });

  it('starts getting messages once it is known as own, as when another window of the profile submitted it', () => {
    event('queue_start', { run_id: 'r1' });
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.size).toBe(0);
    own.add('r1');
    event('node_start', { run_id: 'r1', node_id: 'math', node_type: 'math', progress: '1/2' });
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'loading', title: 'Running Workflow · 1 of 2 · Math' });
  });
});

describe('a failure behind a newer message', () => {
  afterEach(() => dismissAllNotifications());

  it('comes to the front of the messages, still one per run', () => {
    // The real message store, as the island reads it.
    const real = createRunFeedback({
      t: () => i18n.t.bind(i18n) as TFunction,
      now: () => now,
      setTimer: (callback, ms) => setTimeout(callback, ms),
      clearTimer: handle => clearTimeout(handle as ReturnType<typeof setTimeout>),
      toasts: {
        notify,
        update: updateNotification,
        dismiss: dismissNotification,
        isShown: id => getNotificationsSnapshot().some(item => item.id === id),
      },
      runs: () => runs,
      isOwn: () => false,
      copy: () => {},
    });
    real.setHost({ nodeTitle: nodeId => (nodeId === 'math' ? 'Math' : undefined), showNode: vi.fn(), showResults: vi.fn(), showConsole: vi.fn() });
    runs = [record({ run_id: 'r2', status: 'pending' }), record({ run_id: 'r1', status: 'running' })];
    real.onSubmitted('r1', 'First');
    real.onRunEvent('queue_start', { run_id: 'r1' });
    advance(PROGRESS_DELAY_MS);
    real.onSubmitted('r2', 'Second');
    advance(PROGRESS_DELAY_MS);
    expect(getNotificationsSnapshot().map(item => item.id)).toEqual(['run:r2', 'run:r1']);

    real.onRunEvent('node_error', { run_id: 'r1', node_id: 'math', error: 'Division by zero' });
    real.onRunEvent('queue_finish', { run_id: 'r1', status: 'failed' });

    // Run 2 has nothing ahead of it any more.
    expect(getNotificationsSnapshot().map(item => [item.id, item.tone])).toEqual([['run:r1', 'error'], ['run:r2', 'loading']]);
    expect(getNotificationsSnapshot()[0].title).toBe('Math failed: Division by zero');
    real.reset();
  });
});

describe('queued runs', () => {
  it('count down the runs ahead as the queue moves, then say they are starting', () => {
    runs = [
      record({ run_id: 'c', status: 'pending' }),
      record({ run_id: 'b', status: 'pending' }),
      record({ run_id: 'a', status: 'running' }),
    ];
    feedback.onSubmitted('a', 'A');
    feedback.onSubmitted('b', 'B');
    feedback.onSubmitted('c', 'C');
    event('queue_start', { run_id: 'a' });
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.get('run:c')).toMatchObject({ tone: 'info', title: 'Queued (2 ahead)' });

    // The list still shows A running when its end arrives.
    event('queue_finish', { run_id: 'a', status: 'completed' });
    expect(box.shown.get('run:c')).toMatchObject({ title: 'Queued (1 ahead)' });
    expect(box.shown.get('run:b')).toMatchObject({ tone: 'loading', title: 'Starting B' });

    event('queue_start', { run_id: 'b' });
    expect(box.shown.get('run:c')?.title).toBe('Queued (1 ahead)');
    event('queue_finish', { run_id: 'b', status: 'failed' });
    expect(box.shown.get('run:c')).toMatchObject({ tone: 'loading', title: 'Starting C' });
  });

  it('count down when a run ahead is cleared from the queue', () => {
    runs = [
      record({ run_id: 'c', status: 'pending' }),
      record({ run_id: 'b', status: 'pending' }),
      record({ run_id: 'a', status: 'running' }),
    ];
    feedback.onSubmitted('c', 'C');
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.get('run:c')?.title).toBe('Queued (2 ahead)');
    feedback.onCleared(['b']);
    expect(box.shown.get('run:c')?.title).toBe('Queued (1 ahead)');
  });
});

describe('a failure inside a subgraph', () => {
  it('keeps the progress of the outer workflow and points at the subgraph node', () => {
    const showNode = vi.fn();
    feedback.setHost({ nodeTitle: nodeId => (nodeId === 'sub1' ? 'Normalise' : undefined), showNode, showResults: vi.fn(), showConsole: vi.fn() });
    feedback.onSubmitted('r1', 'Calc');
    event('queue_start', { run_id: 'r1' });
    event('node_start', { run_id: 'r1', node_id: 'sub1', node_type: 'subgraph', progress: '3/5' });
    advance(PROGRESS_DELAY_MS);
    expect(box.shown.get('run:r1')?.title).toBe('Running Calc · 3 of 5 · Normalise');
    event('node_start', { run_id: 'r1', node_id: 'math', node_type: 'math', progress: '1/2', subgraph_path: 'sub1' });
    expect(box.shown.get('run:r1')).toMatchObject({ title: 'Running Calc · 3 of 5 · Normalise', progress: 40 });

    event('node_error', { run_id: 'r1', node_id: 'math', error: 'Execution failed for math: Division by zero', subgraph_path: 'sub1.inner' });
    event('node_error', { run_id: 'r1', node_id: 'sub1', error: 'Execution failed for sub1: subgraph failed' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    const toast = box.shown.get('run:r1')!;
    expect(toast.title).toBe('Normalise failed: Division by zero');
    toast.actions!.find(action => action.label === 'Show node')!.onClick(toast.id);
    expect(showNode).toHaveBeenCalledWith('sub1', 'r1');
  });
});

describe('a failure inside a subgraph whose id holds a dot', () => {
  it('gives the message its inner reason', () => {
    feedback.onSubmitted('r1', 'Calc');
    event('node_error', { run_id: 'r1', node_id: 'math', error: 'Execution failed for math: Division by zero', scope: 'subgraph', scoped_id: 'qc.v1/math', subgraph_path: 'qc.v1' });
    event('node_error', { run_id: 'r1', node_id: 'qc.v1', error: 'Execution failed for qc.v1: subgraph failed', scope: 'outer' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    expect(box.shown.get('run:r1')?.title).toBe('qc.v1 failed: Division by zero');
  });
});

describe('the reason of a node with steps inside it', () => {
  const inner = (error: string) =>
    event('node_error', { run_id: 'r1', node_id: 'bad', error, scope: 'subgraph', scoped_id: 'sub/bad', subgraph_path: 'sub' });
  const host = (error: string) => {
    event('node_error', { run_id: 'r1', node_id: 'sub', error, scope: 'outer' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    return box.shown.get('run:r1')!;
  };

  it('is its own time limit when the step inside was allowed to fail', () => {
    feedback.onSubmitted('r1', 'Calc');
    inner('Execution failed for bad: the inner step failed');
    const { title } = host("Execution failed for sub: Sub-workflow 'inner' timed out: it was not finished after 2 seconds and was stopped.");
    expect(title).toMatch(/^sub failed: Sub-workflow 'inner' timed out: it was not finished after 2 seconds/);
    expect(title).not.toContain('the inner step failed');
  });

  it('is that of the step inside when its own message repeats it, cut short', () => {
    const reason = `Execution failed for bad: the inner step failed ${'x'.repeat(700)}`;
    feedback.onSubmitted('r1', 'Calc');
    inner(reason);
    const { title } = host(`Execution failed for sub: Sub-workflow 'inner' did not complete: ${`bad: ${reason}`.slice(0, 500)}`);
    expect(title).toMatch(/^sub failed: the inner step failed x/);
  });
});

describe('a failure that a loop or a try/catch handled', () => {
  it('is not named as the cause of a run that fails later at another step', () => {
    feedback.onSubmitted('r1', 'Calc');
    event('queue_start', { run_id: 'r1' });
    event('node_error', { run_id: 'r1', node_id: 'fetch', error: 'Execution failed for fetch: timeout', scope: 'try_catch', scoped_id: 'guard@try-1/fetch' });
    event('node_error', { run_id: 'r1', node_id: 'align', error: 'Execution failed for align: no index', scope: 'outer' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    expect(box.shown.get('run:r1')?.title).toBe('align failed: no index');
  });

  it('inside a subgraph is not the reason of another step either', () => {
    feedback.onSubmitted('r1', 'Calc');
    event('node_error', { run_id: 'r1', node_id: 'math', error: 'handled inside', scope: 'subgraph', subgraph_path: 'sub1' });
    event('node_error', { run_id: 'r1', node_id: 'align', error: 'Execution failed for align: no index', scope: 'outer' });
    event('queue_finish', { run_id: 'r1', status: 'failed' });
    expect(box.shown.get('run:r1')?.title).toBe('align failed: no index');
  });
});

describe('a run stopped by a restart of the engine', () => {
  it('is not called cancelled', () => {
    feedback.onSubmitted('r1', 'Calc');
    event('queue_start', { run_id: 'r1' });
    event('queue_finish', { run_id: 'r1', status: 'interrupted' });
    expect(feedback.phaseOf('r1')).toBe('interrupted');
    expect(box.shown.get('run:r1')).toMatchObject({ tone: 'warning', title: 'Run stopped by a restart', message: 'Calc' });
    expect(box.history.some(toast => toast.title === 'Run cancelled')).toBe(false);
  });

  it('is worded as a restart in Spanish too', async () => {
    await setLanguage('es');
    feedback.onSubmitted('r1', 'Calc');
    event('queue_finish', { run_id: 'r1', status: 'interrupted' });
    expect(box.shown.get('run:r1')?.title).toBe('Ejecución detenida por un reinicio');
  });
});

describe('unfinished runs', () => {
  it('include runs seen only through their events, until they end', () => {
    event('queue_submit', { run_id: 'agent-run' });
    feedback.onSubmitted('mine', 'Calc');
    event('queue_finish', { run_id: 'done', status: 'completed' });
    expect(feedback.unfinishedRunIds().sort()).toEqual(['agent-run', 'mine']);
    event('queue_finish', { run_id: 'agent-run', status: 'completed' });
    expect(feedback.unfinishedRunIds()).toEqual(['mine']);
  });
});

describe('a dry run', () => {
  it('reports what would run in one info toast whose action opens the console', () => {
    feedback.onDryRun({ wouldRun: 3, fromCache: 2 });
    feedback.onDryRun({ wouldRun: 1, fromCache: 0 });
    const toasts = [...box.shown.values()];
    expect(toasts).toHaveLength(1);
    expect(toasts[0]).toMatchObject({ tone: 'info', title: 'Dry run: 1 node would run, 0 from cache' });
    expect(toasts[0].actions?.map(action => action.label)).toEqual(['Show plan']);
    toasts[0].actions?.[0].onClick(toasts[0].id);
    expect(showConsole).toHaveBeenCalledOnce();
    expect(feedback.unfinishedRunIds()).toEqual([]);
  });

  it('warns when it has something to tell about the run, until a dry run without it', () => {
    feedback.onDryRun({ wouldRun: 2, fromCache: 0, message: 'The run stops at this step: Sort' });
    expect([...box.shown.values()]).toEqual([expect.objectContaining({
      tone: 'warning', title: 'Dry run: 2 nodes would run, 0 from cache', message: 'The run stops at this step: Sort',
    })]);

    feedback.onDryRun({ wouldRun: 2, fromCache: 0 });
    const toasts = [...box.shown.values()];
    expect(toasts).toHaveLength(1);
    expect(toasts[0]).toMatchObject({ tone: 'info', title: 'Dry run: 2 nodes would run, 0 from cache' });
    expect(toasts[0].message).toBeUndefined();
  });

  it('counts the planned nodes that would execute and those that come from the cache', () => {
    expect(dryRunSummary([
      { node_id: 'a', cache: { hit: true } },
      { node_id: 'b', cache: { hit: false } },
      { node_id: 'c' },
      { node_id: 'd', status: 'muted', cache: { hit: false } },
      { node_id: 'e', status: 'resumed', cache: { hit: false } },
      null,
    ], 6)).toEqual({ wouldRun: 2, fromCache: 1 });
    // An engine that lists no nodes: every step of its order would run.
    expect(dryRunSummary(undefined, 4)).toEqual({ wouldRun: 4, fromCache: 0 });
  });

  it('counts nodes in Spanish too', async () => {
    await setLanguage('es');
    feedback.onDryRun({ wouldRun: 3, fromCache: 2 });
    expect([...box.shown.values()][0].title).toBe('Vista previa: se ejecutarían 3 nodos, 2 desde la caché');
  });
});

import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import i18n from '../i18n';
import { ApiError } from '../api/client';
import { runFeedback, PROGRESS_DELAY_MS } from '../features/runFeedback/runFeedback';
import { handleRunEvent } from '../features/runs/bindRunEvents';
import { ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import { followSnapshot } from '../features/runs/storedRun';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { getDefaultStore } from 'jotai';
import { flushLogs, logIndexAtom, setLogs } from '../state/logs';
import { nodePreviewsAtom } from '../state/nodePreviews';
import { nodeDownloadProgressAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, getRuns, setRuns, updateRun } from '../state/runs';
import type { RunRecord } from '../types';
import { previewUrl } from '../utils/nodePreview';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: mocks.apiGet,
}));

const t = i18n.t.bind(i18n) as TFunction;
const NOTHING_LISTED: ReadonlySet<string> = new Set();

function send(type: string, data: Record<string, unknown> = {}) {
  handleRunEvent({ type, data }, { t });
}

function record(patch: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord {
  return { workflow_name: 'Workflow', status: 'running', node_statuses: [], node_outputs: {},
    execution_plan: [], previews: {}, artifacts: {}, ...patch };
}

function runToasts() {
  return getNotificationsSnapshot().filter(item => item.id.startsWith('run:'));
}

const runToast = (runId: string) => runToasts().find(item => item.id === `run:${runId}`);

function notFound(runId: string) {
  return new ApiError(`Run '${runId}' not found`, 404, 'Not Found', { detail: 'not found' });
}

beforeEach(async () => {
  await i18n.changeLanguage('en');
  vi.useFakeTimers();
  mocks.apiGet.mockReset();
  setRuns([]);
  runFeedback.reset();
  dismissAllNotifications();
});

afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  getDefaultStore().set(ownRunIdsAtom, new Set<string>());
  vi.useRealTimers();
});

describe('a queue cleared by another client', () => {
  it('ends the messages of the runs that were waiting, quietly, and takes them off the list', async () => {
    setRuns([
      record({ run_id: 'waiting', workflow_name: 'Second', status: 'pending' }),
      record({ run_id: 'busy', workflow_name: 'First', status: 'running' }),
    ]);
    runFeedback.onSubmitted('busy', 'First');
    runFeedback.onSubmitted('waiting', 'Second');
    send('queue_start', { run_id: 'busy' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    expect(runToast('waiting')).toMatchObject({ title: 'Queued (1 ahead)' });

    mocks.apiGet.mockResolvedValue({ run_id: 'waiting', status: 'cancelled', node_statuses: [], execution_plan: [] });
    send('queue_clear', { cleared: 1 });

    await vi.waitFor(() => expect(runToast('waiting')).toBeUndefined());
    expect(mocks.apiGet).toHaveBeenCalledTimes(1);
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/waiting');
    expect(getRuns().map(run => run.run_id)).toEqual(['busy']);
    expect(runToasts().map(item => item.id)).toEqual(['run:busy']);
    expect(getNotificationsSnapshot().some(item => item.title === 'Run cancelled')).toBe(false);
    expect(runFeedback.phaseOf('waiting')).toBe('cancelled');
  });

  it('also ends a waiting run it knows only from its events', async () => {
    // Submitted from this profile before the page was reloaded.
    rememberOwnRun('earlier-run');
    send('queue_submit', { run_id: 'earlier-run', status: 'pending' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    expect(runToast('earlier-run')).toMatchObject({ tone: 'loading' });

    mocks.apiGet.mockResolvedValue({ run_id: 'earlier-run', status: 'cancelled' });
    send('queue_clear', { cleared: 1 });

    await vi.waitFor(() => expect(runToast('earlier-run')).toBeUndefined());
    expect(runFeedback.unfinishedRunIds()).toEqual([]);
  });

  it('leaves a run the server still has waiting', async () => {
    setRuns([record({ run_id: 'later', status: 'pending' })]);
    runFeedback.onSubmitted('later', 'Later');
    mocks.apiGet.mockResolvedValue({ run_id: 'later', status: 'pending', node_statuses: [], execution_plan: [] });
    send('queue_clear', { cleared: 2 });

    await vi.waitFor(() => expect(mocks.apiGet).toHaveBeenCalledWith('/api/runs/later'));
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    expect(getRuns()[0]).toMatchObject({ run_id: 'later', status: 'pending' });
    expect(runToast('later')).toMatchObject({ tone: 'loading', title: 'Starting Later' });
  });
});

describe('a run another client started', () => {
  it('is followed in the run list, but neither its progress nor its failure raises a message', async () => {
    send('queue_submit', { run_id: 'agent-run', status: 'pending' });
    send('queue_start', { run_id: 'agent-run' });
    send('node_start', { run_id: 'agent-run', node_id: 'math', node_type: 'math', progress: '1/1' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    expect(getRuns().find(run => run.run_id === 'agent-run')?.status).toBe('running');

    mocks.apiGet.mockResolvedValue({ run_id: 'agent-run', status: 'failed', node_statuses: [], execution_plan: [] });
    send('node_error', { run_id: 'agent-run', node_id: 'math', error: 'Execution failed for math: Division by zero' });
    send('queue_error', { run_id: 'agent-run', error: 'Workflow failed' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);

    expect(getRuns().find(run => run.run_id === 'agent-run')?.status).toBe('error');
    expect(runFeedback.phaseOf('agent-run')).toBe('failed');
    expect(runToasts()).toEqual([]);
  });
});

describe('after a snapshot that does not list a run', () => {
  it('ends the message of a run seen only through its events', async () => {
    // Submitted from this profile before the page was reloaded.
    rememberOwnRun('earlier-run');
    send('queue_submit', { run_id: 'earlier-run', status: 'pending' });
    send('queue_start', { run_id: 'earlier-run' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    expect(runToast('earlier-run')).toMatchObject({ tone: 'loading', expiresAt: null });
    // queue_start made a record; a run that never started has none.
    setRuns([]);

    mocks.apiGet.mockResolvedValue({ run_id: 'earlier-run', status: 'completed', finished_at: 1_762_905_600 });
    followSnapshot(NOTHING_LISTED);

    await vi.waitFor(() => expect(runToast('earlier-run')?.tone).toBe('success'));
    expect(runToasts()).toHaveLength(1);
    expect(getRuns()).toEqual([]);
  });

  it('words a run stopped by a restart as a restart, and does not tag its nodes as cancelled', async () => {
    setRuns([record({
      run_id: 'r1', workflow_name: 'Calc', status: 'running', execution_plan: ['a', 'b'],
      node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'running' }],
    })]);
    runFeedback.onSubmitted('r1', 'Calc');
    send('queue_start', { run_id: 'r1' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);

    mocks.apiGet.mockResolvedValue({
      run_id: 'r1', status: 'interrupted', finished_at: 1_762_905_600, execution_plan: ['a', 'b'], node_statuses: [],
    });
    followSnapshot(NOTHING_LISTED);

    await vi.waitFor(() => expect(runToast('r1')).toMatchObject({ tone: 'warning', title: 'Run stopped by a restart', message: 'Calc' }));
    expect(getRuns()[0]).toMatchObject({
      status: 'cancelled',
      node_statuses: [
        { node_id: 'a', status: 'completed' },
        { node_id: 'b', status: 'skipped', skip_reason: 'interrupted', ended_at: '2025-11-12T00:00:00.000Z' },
      ],
    });
    expect(getNotificationsSnapshot().some(item => item.title === 'Run cancelled')).toBe(false);
  });

  it('closes quietly a run the server no longer has, leaving no node running', async () => {
    setRuns([record({
      run_id: 'gone', status: 'running', execution_plan: ['a'], node_statuses: [{ node_id: 'a', status: 'running' }],
    })]);
    runFeedback.onSubmitted('gone', 'Calc');
    send('queue_start', { run_id: 'gone' });
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS);
    expect(runToast('gone')).toMatchObject({ tone: 'loading' });

    mocks.apiGet.mockRejectedValue(notFound('gone'));
    followSnapshot(NOTHING_LISTED);

    await vi.waitFor(() => expect(runToast('gone')).toBeUndefined());
    expect(getRuns()[0].status).toBe('cancelled');
    expect(getRuns()[0].node_statuses).toEqual([expect.objectContaining({ node_id: 'a', status: 'skipped' })]);
    expect(getRuns()[0].node_statuses[0].skip_reason).toBeUndefined();
    expect(runToasts()).toEqual([]);
    expect(runFeedback.phaseOf('gone')).toBe('cancelled');
  });

  it('keeps a run the server could not be asked about as it is', async () => {
    setRuns([record({ run_id: 'r1', status: 'running', node_statuses: [{ node_id: 'a', status: 'running' }] })]);
    mocks.apiGet.mockRejectedValue(new ApiError('Server error', 500, 'Internal Server Error', null));
    followSnapshot(NOTHING_LISTED);
    await vi.waitFor(() => expect(mocks.apiGet).toHaveBeenCalled());
    await vi.advanceTimersByTimeAsync(0);
    expect(getRuns()[0]).toMatchObject({ status: 'running', node_statuses: [{ node_id: 'a', status: 'running' }] });
  });
});

describe('the workflow a run belongs to', () => {
  it('is learnt from the stored run when the run ends', async () => {
    send('queue_start', { run_id: 'agent-run' });
    expect(getRuns()[0].workflow_id).toBeUndefined();
    mocks.apiGet.mockResolvedValue({ run_id: 'agent-run', workflow_id: 'wf-agent', status: 'completed', node_statuses: [], execution_plan: [] });
    send('queue_finish', { run_id: 'agent-run', status: 'completed' });
    await vi.waitFor(() => expect(getRuns()[0].workflow_id).toBe('wf-agent'));
  });
});

describe('a live end of a run stopped by a restart', () => {
  it('marks the nodes its record leaves out as stopped by the restart', async () => {
    setRuns([record({ run_id: 'r1', node_statuses: [{ node_id: 'a', status: 'running' }] })]);
    mocks.apiGet.mockResolvedValue({ run_id: 'r1', status: 'interrupted', node_statuses: [], execution_plan: [] });
    send('queue_finish', { run_id: 'r1', status: 'interrupted' });
    expect(getRuns()[0].status).toBe('cancelled');
    await vi.waitFor(() => expect(getRuns()[0].node_statuses).toEqual([
      expect.objectContaining({ node_id: 'a', status: 'skipped', skip_reason: 'interrupted' }),
    ]));
  });
});

describe('the end of a run', () => {
  it('does not guess how the steps ended before its record is read', async () => {
    setRuns([record({ run_id: 'r1', node_statuses: [{ node_id: 'a', status: 'running' }, { node_id: 'b', status: 'running' }] })]);
    mocks.apiGet.mockResolvedValue({
      run_id: 'r1', status: 'failed', node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'failed', error: 'bad' }],
    });
    send('queue_error', { run_id: 'r1', error: 'Workflow failed' });
    expect(getRuns()[0]).toMatchObject({ status: 'error', node_statuses: [{ status: 'running' }, { status: 'running' }] });
    expect(mocks.apiGet).not.toHaveBeenCalled();
    send('queue_finish', { run_id: 'r1', status: 'failed' });
    await vi.waitFor(() => expect(getRuns()[0].node_statuses).toMatchObject([{ status: 'completed' }, { status: 'error', error: 'bad' }]));
    expect(mocks.apiGet).toHaveBeenCalledExactlyOnceWith('/api/runs/r1');
  });

  it('keeps the end its events told when the engine forgot the run at once', async () => {
    setRuns([record({ run_id: 'r1', node_statuses: [{ node_id: 'a', status: 'running' }] })]);
    mocks.apiGet.mockRejectedValue(notFound('r1'));
    send('queue_finish', { run_id: 'r1', status: 'completed', timestamp: '2026-11-20T10:00:00.000Z' });
    await vi.waitFor(() => expect(getRuns()[0].node_statuses[0].status).toBe('skipped'));
    expect(getRuns()[0]).toMatchObject({ status: 'completed', end_time: '2026-11-20T10:00:00.000Z' });
  });

  it('shows a run another client cancelled as cancelled, with a step still at work stopping', () => {
    setRuns([record({ run_id: 'r1', node_statuses: [{ node_id: 'a', status: 'running' }] }), record({ run_id: 'waiting', status: 'pending' })]);
    send('queue_cancel', { run_id: 'r1' });
    send('queue_cancel', { run_id: 'waiting' });
    send('queue_cancel', { run_id: 'unknown' });
    expect(getRuns().map(run => [run.run_id, run.status])).toEqual([['r1', 'cancelled'], ['waiting', 'cancelled']]);
    expect(getRuns()[0].node_statuses).toEqual([{ node_id: 'a', status: 'running' }]);
  });
});

describe('a step inside another one', () => {
  it('leaves a node of the canvas with the same id alone, and tells the subgraph node which one failed', () => {
    setRuns([record({ run_id: 'r1', node_statuses: [{ node_id: 'math', status: 'completed' }] })]);
    send('node_start', { run_id: 'r1', node_id: 'sub', scope: 'outer' });
    send('node_start', { run_id: 'r1', node_id: 'math', scope: 'subgraph', scoped_id: 'sub/math', subgraph_path: 'sub' });
    send('node_error', { run_id: 'r1', node_id: 'math', error: 'no', scope: 'subgraph', scoped_id: 'sub/math', subgraph_path: 'sub' });
    expect(getRuns()[0].node_statuses).toMatchObject([
      { node_id: 'math', status: 'completed' },
      { node_id: 'sub', status: 'running', failed_inside: { node_id: 'math', path: ['sub'] } },
    ]);
  });

  it.each([
    ['a subgraph whose id holds a dot', 'qc.v1/math', 'qc.v1', ['qc.v1']],
    ['one in another, both with a dot', 'top.x/a.b/math', 'top.x.a.b', ['top.x', 'a.b']],
    ['a subgraph in a loop', 'loop@0003/sub/math', 'sub', ['sub']],
    ['a loop in a subgraph', 'sub/loop@0001/math', 'sub', ['sub']],
    ['a try/catch in a subgraph', 'sub/guard@try-1/math', 'sub', ['sub']],
    ['an event that names only the path', undefined, 'sub.inner', ['sub', 'inner']],
  ])('is filed under the right nodes: %s', (_name, scoped_id, subgraph_path, path) => {
    setRuns([record({ run_id: 'r1' })]);
    send('node_start', { run_id: 'r1', node_id: path[0] });
    send('node_error', { run_id: 'r1', node_id: 'math', error: 'no', scope: 'subgraph', scoped_id, subgraph_path });
    expect(getRuns()[0].node_statuses).toMatchObject([{ node_id: path[0], failed_inside: { node_id: 'math', path } }]);
  });

  it.each([
    ['a Sub-Workflow', 'sub/plot', 'sub', 'sub/plot'],
    ['one in a loop', 'each@0002/sub/plot', 'sub', 'sub/plot'],
    ['one inside another', 'sub/deeper/plot', 'sub.deeper', 'sub/deeper/plot'],
    ['a loop in one', 'sub/each@0002/plot', 'sub', 'sub/plot'],
  ])('leaves no line, picture or download on the canvas step with its id: %s', (_name, scoped_id, subgraph_path, key) => {
    setRuns([record({ run_id: 'r1' })]);
    setLogs([]);
    getDefaultStore().set(nodeDownloadProgressAtom, {});
    for (const place of [{ scope: 'outer' }, { scope: 'subgraph', scoped_id, subgraph_path }]) {
      const step = { run_id: 'r1', node_id: 'plot', ...place };
      const { scope: _notOnALine, ...line } = step;
      const whose = 'scoped_id' in place ? 'inner' : 'own';
      send('node_start', step);
      send('log', { ...line, level: 'info', message: `${whose} line` });
      send('node_download_progress', { ...step, downloaded_bytes: 1, total_bytes: 2, url: whose });
      send('preview', { ...step, path: `/${whose}.png` });
      send('node_error', { ...step, error: `${whose} reason` });
      send('cancelled', line);
    }
    flushLogs();
    const { byNode } = getDefaultStore().get(logIndexAtom);
    expect([...byNode.keys()]).toEqual(['plot', key]);
    expect(byNode.get('plot')?.map(line => line.message)).toEqual(byNode.get(key)?.map(line => line.message.replace('inner', 'own')));
    expect(byNode.get(key)?.map(line => line.message)).toEqual(expect.arrayContaining(['inner line', expect.stringContaining('inner reason')]));
    expect(getRuns()[0].previews).toEqual({ plot: '/own.png', [key]: '/inner.png' });
    expect(Object.entries(getDefaultStore().get(nodeDownloadProgressAtom)).map(([at, { url }]) => [at, url])).toEqual([['r1/plot', 'own'], [`r1/${key}`, 'inner']]);
    setLogs([]);
  });

  it('paints a step of a loop body with its latest pass', () => {
    setRuns([record({ run_id: 'r1' })]);
    for (const type of ['node_start', 'node_complete', 'node_start']) {
      send(type, { run_id: 'r1', node_id: 'align', scope: 'loop_body', scoped_id: 'loop@0003/align' });
    }
    expect(getRuns()[0].node_statuses).toMatchObject([{ node_id: 'align', status: 'running' }]);
  });
});

describe('a bypassed node', () => {
  it('keeps what it passed on, what it left empty and why it passed nothing', () => {
    setRuns([record({ run_id: 'r1' })]);
    send('node_bypass', { run_id: 'r1', node_id: 'merge', passed: { out: 'left', bad: 7 }, inactive_outputs: ['log'] });
    send('node_bypass', { run_id: 'r1', node_id: 'trim', passed: {}, why_nothing_passed: 'no input of type FASTQ' });
    const [merge, trim] = getRuns()[0].node_statuses;
    expect(merge).toMatchObject({ status: 'skipped', skip_reason: 'bypassed', passed: { out: 'left' }, inactive_outputs: ['log'] });
    expect(trim).toMatchObject({ skip_reason: 'bypassed', passed: {}, why_nothing_passed: 'no input of type FASTQ' });
  });
});

describe('previews of a step that is tried again', () => {
  const previews = () => getRuns()[0].previews;
  const show = (nodeId: string, path: string, scoped_id?: string) => send('preview', { run_id: 'r1', node_id: nodeId, path, ...(scoped_id && { scoped_id }) });
  const retry = (nodeId: string, scoped_id?: string) => send('node_retry', { run_id: 'r1', node_id: nodeId, attempt: 2, ...(scoped_id && { scoped_id }) });

  beforeEach(() => setRuns([record({ run_id: 'r1' }), record({ run_id: 'r2', previews: { plot: 'other.png' } })]));

  it('forgets the plot of the failed attempt at once and shows the next one', () => {
    show('plot', '/runs/r1/plot/a.png');
    show('table', '/runs/r1/table/t.tsv');
    retry('plot');
    expect(previews()).toEqual({ table: '/runs/r1/table/t.tsv' });
    show('plot', '/runs/r1/plot/b.png');
    expect(previews()).toEqual({ plot: '/runs/r1/plot/b.png', table: '/runs/r1/table/t.tsv' });
    expect(getRuns()[1].previews).toEqual({ plot: 'other.png' });
  });

  it('gives the next plot another address, because it has the path of the last one and the browser keeps that picture', () => {
    const seen: string[] = [];
    const stop = getDefaultStore().sub(nodePreviewsAtom, () => {
      const shown = getDefaultStore().get(nodePreviewsAtom).plot;
      seen.push(shown ? previewUrl(shown) : 'nothing');
    });
    getDefaultStore().get(nodePreviewsAtom);
    // The canvas shows the previews of the open workflow only.
    const workflow = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Workflow', description: '', nodes: [], edges: [], outputs: {} };
    getDefaultStore().set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    onTestFinished(() => getDefaultStore().set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() }));
    setRuns([record({ run_id: 'r1', workflow_id: 'wf' })]);
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      if (attempt > 1) retry('plot');
      show('plot', '/runs/r1/plot/p.png');
    }
    // The end of the run brings the stored previews: the same file, so nothing is loaded again.
    updateRun('r1', { status: 'completed', previews: { plot: '/runs/r1/plot/p.png' } });
    stop();
    const address = '/api/previews/r1/plot?path=%2Fruns%2Fr1%2Fplot%2Fp.png';
    expect(seen.slice(-5)).toEqual([address, 'nothing', `${address}&retry=1`, 'nothing', `${address}&retry=2`]);
  });

  it('forgets what the steps inside a retried group showed, and nothing of a step beside it', () => {
    show('plot', '/runs/r1/A/plot/p.png', 'A/plot');
    show('deep', '/runs/r1/A/loop/iterations/0001/deep/p.png', 'A/loop@0001/deep');
    show('beside', '/runs/r1/AB/beside/p.png', 'AB/beside');
    show('AB', '/runs/r1/AB/report.html');
    retry('A');
    expect(Object.keys(previews())).toEqual(['AB/beside', 'AB']);
  });

  it('keeps the plot of another pass when one pass of a loop tries its step again', () => {
    show('plot', '/runs/r1/loop/iterations/0001/plot/p.png', 'loop@0001/plot');
    retry('plot', 'loop@0002/plot');
    expect(previews()).toEqual({ plot: '/runs/r1/loop/iterations/0001/plot/p.png' });
    retry('plot', 'loop@0001/plot');
    expect(previews()).toEqual({});
  });

  it('forgets the last pass of a loop inside a group, which has one entry for all passes', () => {
    show('plot', '/runs/r1/A/loop/iterations/0001/plot/p.png', 'A/loop@0001/plot');
    show('plot', '/runs/r1/A/loop/iterations/0002/plot/p.png', 'A/loop@0002/plot');
    expect(previews()).toEqual({ 'A/plot': '/runs/r1/A/loop/iterations/0002/plot/p.png' });
    retry('plot', 'A/loop@0002/plot');
    expect(previews()).toEqual({});
  });
});

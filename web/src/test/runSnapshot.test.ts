import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../i18n';
import { PROGRESS_DELAY_MS, runFeedback } from '../features/runFeedback/runFeedback';
import { nodeResultAtomFamily, workflowLinksHashes, workflowParamsHashes } from '../features/runFeedback/runResults';
import { bindRunEvents } from '../features/runs/bindRunEvents';
import { readRun } from '../features/runs/storedRun';
import { ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import { activeRunAtom, pickActiveRun } from '../features/runs/runProgress';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { canvasRunAtom, canvasRunScopeAtom, getRuns, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: mocks.apiGet,
}));

const store = getDefaultStore();
const t = i18n.t.bind(i18n) as TFunction;
const TAKEN = '2026-11-20T10:00:10.000000+00:00';
const BEFORE = '2026-11-20T10:00:09.000000+00:00';
const AFTER = '2026-11-20T10:00:11.000000+00:00';

type Entry = Record<string, unknown>;
const entry = (run_id: string, status: string, patch: Entry = {}): Entry => ({
  run_id, status, workflow_id: 'wf', workflow_name: 'Calc', created_at: 1_763_632_800, started_at: status === 'pending' ? null : 1_763_632_801,
  finished_at: null, execution_plan: ['a', 'b'], node_statuses: [], ...patch,
});
const snapshot = (queue: { pending?: Entry[]; running?: Entry[] } | null, timestamp: string | undefined = TAKEN) => ({
  type: 'snapshot', v: 1, data: { timestamp, queue: queue && { pending: [], running: [], max_concurrent: 1, ...queue } },
});
const record = (patch: Partial<RunRecord> & Pick<RunRecord, 'run_id'>): RunRecord => ({
  workflow_name: 'Calc', status: 'running', node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {}, ...patch,
});
const workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Calc', description: '', edges: [], outputs: {},
  nodes: [{ id: 'a', type: 'x', position: [0, 0], params: { n: 1 } }, { id: 'b', type: 'x', position: [0, 0], params: {} }],
} as unknown as Workflow;

let routes: Record<string, unknown>;
let send: (message: unknown) => void;
let unbind: () => void;
const paths = () => mocks.apiGet.mock.calls.map(([path]) => path as string);
const toast = (runId: string) => getNotificationsSnapshot().find(item => item.id === `run:${runId}`);
const run = (runId: string) => getRuns().find(item => item.run_id === runId);

/** Lets the modules loaded on first use, and what they ask for, settle. */
const settle = () => vi.advanceTimersByTimeAsync(50);

beforeEach(async () => {
  await i18n.changeLanguage('en');
  await Promise.all([import('../features/runs/storedRun'), import('../features/runs/runLogs')]);
  vi.useFakeTimers();
  routes = { '/api/history': { history: [] } };
  mocks.apiGet.mockReset();
  mocks.apiGet.mockImplementation(async (path: string) => {
    if (path in routes) return routes[path];
    throw new Error(`unexpected ${path}`);
  });
  setRuns([]);
  setLogs([]);
  runFeedback.reset();
  dismissAllNotifications();
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
  let handler: (message: unknown) => void = () => {};
  unbind = bindRunEvents(t, next => { handler = next; return () => { handler = () => {}; }; });
  send = message => handler(message);
});

afterEach(() => {
  unbind();
  runFeedback.reset();
  dismissAllNotifications();
  vi.useRealTimers();
});

describe('the record of a run whose workflow a program sent', () => {
  const link = { id: 'l', from: { node: 'a', output: 'o' }, to: { node: 'b', input: 'i' } };
  const linked = { ...workflow, edges: [link] } as unknown as Workflow;
  const ended = async (sent: unknown) => {
    setRuns([record({ run_id: 'r', workflow_id: 'wf' })]);
    runFeedback.onRunEvent('queue_start', { run_id: 'r' });
    routes['/api/runs/r'] = { run_id: 'r', status: 'completed', workflow_id: 'wf', workflow: sent, result: { node_results: { a: { status: 'completed', outputs: { value: 7 } } } } };
    await readRun('r');
    expect(run('r')).toMatchObject({ status: 'completed', node_outputs: { a: { value: 7 } } });
    expect(runFeedback.unfinishedRunIds()).not.toContain('r');
    return run('r')!;
  };

  it('is applied, and compared with the open workflow, when its links are in the flat form', async () => {
    const flat = await ended({ ...workflow, edges: [{ from_node: 'a', from_output: 'o', to_node: 'b', to_input: 'i' }] });
    expect(flat.node_links_hash).toEqual(workflowLinksHashes(linked));
    store.set(canvasRunScopeAtom, { workflow: linked, editorMode: false, cloudSources: new Map() });
    expect(store.get(nodeResultAtomFamily('a'))).toMatchObject({ outputs: { value: 7 }, stale: false });
  });

  it('is applied without a word about the links when one of them cannot be read', async () => {
    const half = await ended({ ...workflow, edges: [link, { from_node: 'a' }] });
    expect(half.node_params_hash).toEqual(workflowParamsHashes(workflow));
    expect(half.node_links_hash).toBeUndefined();
  });

  it('is applied without fingerprints when its workflow is no workflow', async () => {
    expect((await ended({ ...workflow, nodes: [null] })).node_params_hash).toBeUndefined();
  });
});

describe('the snapshot when the page is loaded during a run', () => {
  const running = entry('r1', 'running', { node_statuses: [{ node_id: 'a', status: 'completed', type: 'x' }, { node_id: 'b', status: 'running', type: 'x' }] });

  it('restores the queue, the steps and, for an own run, the Stop state and the message', async () => {
    rememberOwnRun('r1');
    routes['/api/runs/r1'] = { ...running, workflow, result: null };
    send(snapshot({ running: [running], pending: [entry('r2', 'pending'), entry('r3', 'pending')] }));

    // Newest first: the run that starts last leads.
    expect(getRuns().map(item => [item.run_id, item.status])).toEqual([['r3', 'pending'], ['r2', 'pending'], ['r1', 'running']]);
    expect(run('r1')?.node_statuses.map(node => [node.node_id, node.status])).toEqual([['a', 'completed'], ['b', 'running']]);
    expect(store.get(activeRunAtom)?.run_id).toBe('r1');
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS + 50);
    expect(toast('r1')).toMatchObject({ tone: 'loading', title: 'Running Calc · 2 of 2 · x' });
  });

  it("restores someone else's run into the list only", async () => {
    routes['/api/runs/r1'] = { ...running, workflow, result: null };
    send(snapshot({ running: [running] }));
    await vi.advanceTimersByTimeAsync(PROGRESS_DELAY_MS + 50);
    expect(run('r1')?.status).toBe('running');
    expect(store.get(activeRunAtom)).toBeNull();
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('picks the run that starts first among waiting ones', () => {
    send(snapshot({ pending: [entry('first', 'pending'), entry('second', 'pending')] }));
    expect(pickActiveRun(getRuns(), 'wf', new Set(['first', 'second']))?.run_id).toBe('first');
  });

  it('paints the run at work on the canvas while another run of the workflow waits', () => {
    send(snapshot({ running: [running], pending: [entry('r2', 'pending')] }));
    expect(store.get(canvasRunAtom)?.run_id).toBe('r1');
    setRuns(runs => runs.map(item => (item.run_id === 'r1' ? { ...item, status: 'completed' } : item)));
    expect(store.get(canvasRunAtom)?.run_id).toBe('r2');
  });

  it('leaves everything as it is for a backend without a queue', () => {
    setRuns([record({ run_id: 'r1' })]);
    send(snapshot(null));
    expect(getRuns().map(item => item.run_id)).toEqual(['r1']);
    expect(mocks.apiGet).not.toHaveBeenCalled();
  });

  it('reads what the shown run stored, and marks a node edited since as stale', async () => {
    store.set(canvasRunScopeAtom, {
      workflow: { ...workflow, nodes: [{ ...workflow.nodes[0], params: { n: 2 } }, workflow.nodes[1]] }, editorMode: false, cloudSources: new Map(),
    });
    routes['/api/runs/done'] = { run_id: 'done', status: 'completed', workflow, execution_plan: ['a', 'b'], result: { node_results: { a: { status: 'completed', outputs: { value: 7 } } } } };
    setRuns([record({ run_id: 'done', workflow_id: 'wf', status: 'completed', node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'completed' }] })]);
    send(snapshot({}));
    await settle();
    expect(run('done')?.node_params_hash).toEqual(workflowParamsHashes(workflow));
    expect(store.get(nodeResultAtomFamily('a'))).toMatchObject({ outputs: { value: 7 }, stale: true });
    expect(store.get(nodeResultAtomFamily('b'))).toMatchObject({ stale: false });
    // An old run is no news.
    expect(getNotificationsSnapshot()).toEqual([]);
  });
});

describe('a later snapshot, after a drop or a lost backlog', () => {
  it('makes the waiting and running runs equal to it and keeps the finished ones', () => {
    setRuns([
      record({ run_id: 'r2', workflow_id: 'wf', status: 'pending', workflow_name: 'Calc (2/2)', execution_plan: ['b'] }),
      record({
        run_id: 'r1', workflow_id: 'wf', execution_plan: ['a', 'b'],
        node_statuses: [{ node_id: 'a', status: 'running', started_at: BEFORE }, { node_id: 'body', status: 'running' }],
        node_outputs: { a: { value: 1 } },
      }),
      record({ run_id: 'old', status: 'completed', node_statuses: [{ node_id: 'a', status: 'completed' }] }),
    ]);
    const old = run('old');
    send(snapshot({ running: [
      entry('r1', 'running', { node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'running' }] }),
      entry('r2', 'running'),
    ] }));
    expect(getRuns().map(item => [item.run_id, item.status])).toEqual([['r2', 'running'], ['r1', 'running'], ['old', 'completed']]);
    expect(run('r1')?.node_statuses).toEqual([{ node_id: 'a', status: 'completed', started_at: BEFORE }, { node_id: 'b', status: 'running' }]);
    expect(run('r1')?.node_outputs).toEqual({ a: { value: 1 } });
    // What only this editor knows of its run stays: its name and the plan of a selection.
    expect(run('r2')).toMatchObject({ workflow_name: 'Calc (2/2)', execution_plan: ['b'] });
    expect(run('old')).toBe(old);
  });

  it('does not bring back a run whose end is known', () => {
    setRuns([record({ run_id: 'r1', status: 'cancelled' })]);
    send(snapshot({ running: [entry('r1', 'running')] }));
    expect(run('r1')?.status).toBe('cancelled');
  });

  it('ignores the state of events from before it was taken, but keeps what they add', () => {
    send(snapshot({ running: [entry('r1', 'running', { node_statuses: [{ node_id: 'a', status: 'completed' }, { node_id: 'b', status: 'running' }] })] }));
    const states = () => run('r1')?.node_statuses.map(node => node.status);
    send({ type: 'node_start', data: { run_id: 'r1', node_id: 'a', timestamp: BEFORE } });
    expect(states()).toEqual(['completed', 'running']);
    send({ type: 'node_complete', data: { run_id: 'r1', node_id: 'a', outputs: { value: 3 }, timestamp: BEFORE } });
    // An earlier try of b.
    send({ type: 'node_error', data: { run_id: 'r1', node_id: 'b', error: 'try 1', timestamp: BEFORE } });
    expect(states()).toEqual(['completed', 'running']);
    expect(run('r1')?.node_outputs).toEqual({ a: { value: 3 } });
    send({ type: 'node_complete', data: { run_id: 'r1', node_id: 'b', timestamp: AFTER } });
    expect(states()).toEqual(['completed', 'completed']);
  });

  it('reads every run it does not list, ends its message and fetches the log lines that were missed', async () => {
    rememberOwnRun('r1');
    setRuns([record({ run_id: 'r1', workflow_id: 'wf', node_params_hash: {}, node_statuses: [{ node_id: 'a', status: 'running' }] }), record({ run_id: 'cloud', options: { cloud: true } })]);
    runFeedback.onSubmitted('r1', 'Calc');
    runFeedback.onSubmitted('cloud', 'Cloud');
    setLogs([{ run_id: 'r1', node_id: 'a', level: 'info', message: 'live line', timestamp: BEFORE }]);
    routes['/api/runs/r1'] = {
      run_id: 'r1', status: 'failed', started_at: 1, finished_at: 1_763_632_900, node_statuses: [{ node_id: 'a', status: 'failed', error: 'Execution failed for a: disk full' }],
    };
    routes['/api/runs/r1/logs?tail=200'] = { finished_at: AFTER, logs: [{ node_id: 'a', level: 'error', message: 'Node failed: disk full', timestamp: AFTER, stream: 'event' }] };
    send(snapshot({}));
    await settle();
    expect(run('r1')).toMatchObject({ status: 'error', node_statuses: [{ node_id: 'a', status: 'error' }] });
    expect(toast('r1')).toMatchObject({ tone: 'error', title: 'a failed: disk full' });
    flushLogs();
    expect(store.get(logsAtom).map(line => line.message)).toEqual(['Node failed: disk full']);
    // The engine knows nothing of a cloud run: it is not asked, and its message stays.
    expect(paths()).toEqual(['/api/runs/r1', '/api/runs/r1/logs?tail=200']);
    expect(runFeedback.phaseOf('cloud')).toBe('queued');
  });

  it("raises no message for someone else's run that failed meanwhile", async () => {
    setRuns([record({ run_id: 'theirs', node_params_hash: {} })]);
    routes['/api/runs/theirs'] = { run_id: 'theirs', status: 'failed', finished_at: 1_763_632_900, node_statuses: [], result: { error: 'boom' } };
    send(snapshot({}));
    await settle();
    expect(run('theirs')?.status).toBe('error');
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('asks for no log of a run that was cancelled while it waited', async () => {
    setRuns([record({ run_id: 'waited', status: 'pending', node_params_hash: {} })]);
    routes['/api/runs/waited'] = { run_id: 'waited', status: 'cancelled', started_at: null, finished_at: 1_763_632_900, node_statuses: [] };
    send(snapshot({}));
    await settle();
    expect(run('waited')?.status).toBe('cancelled');
    expect(paths()).toEqual(['/api/runs/waited']);
  });

  it('lists the runs of others that came and went since the last one, at their place', async () => {
    routes['/api/history'] = { history: [entry('new', 'completed'), entry('mid', 'completed'), entry('old', 'completed')] };
    setRuns([record({ run_id: 'mid', status: 'completed', node_params_hash: {} })]);
    send(snapshot({}));
    await settle();
    expect(paths()).toEqual([]);
    send(snapshot({ pending: [entry('next', 'pending')] }));
    await settle();
    expect(getRuns().map(item => item.run_id)).toEqual(['next', 'new', 'mid', 'old']);
  });

  it('reads the whole stored log of a run that was already going when the page was loaded, once it ends', async () => {
    routes['/api/runs/r1'] = { ...entry('r1', 'completed'), finished_at: 1_763_632_900 };
    routes['/api/runs/r1/logs?tail=200'] = { finished_at: AFTER, logs: [{ node_id: 'a', message: 'from before the reload', timestamp: BEFORE, stream: 'stdout' }] };
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
    send(snapshot({ running: [entry('r1', 'running')] }));
    await settle();
    expect(paths()).toEqual([]);
    send({ type: 'queue_finish', data: { run_id: 'r1', status: 'completed', timestamp: AFTER } });
    await settle();
    flushLogs();
    expect(store.get(logsAtom).map(line => line.message)).toEqual(['from before the reload']);
  });
});

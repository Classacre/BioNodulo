import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunEvent, RunSnapshot } from '@bionodulo/contract';
import { configureWebsiteApi } from '../api/session';
import {
  createRunLedger, EVENT_PAGE_LIMIT, MAX_PAGES_PER_POLL, pollRunEvents, settleOpenSteps, toLocalEvents,
} from '../features/cloudRuns/cloudRunEvents';
import { runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { bindRunEvents } from '../features/runs/bindRunEvents';
import { createCloudRunPoller, RUNS_AT_FULL_PACE } from '../features/runs/pollCloudRun';
import { ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import i18n from '../i18n';
import { appendLog, flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { getRuns, setRuns, updateRun } from '../state/runs';
import type { RunRecord } from '../types';
import { CLOUD_RUN_POLL_VISIBLE_MS } from '../utils/pollingPolicy';

vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));

const store = getDefaultStore();
const t = i18n.getFixedT('en');
const now = Date.parse('2026-12-24T10:00:00Z');
const at = (seconds: number) => new Date(now + seconds * 1000).toISOString();

type Answer = { status: number; body?: unknown; headers?: Record<string, string> };

/** The website's side of one run: its row, its log text and its event log, answered as its routes do. */
class Website {
  snapshot: Partial<RunSnapshot> = { status: 'running' };
  text = '';
  events: RunEvent[] = [];
  /** Answers instead of the event log's. */
  eventAnswers: Answer[] = [];
  pageLimit = EVENT_PAGE_LIMIT;
  requests: string[] = [];

  constructor(readonly runId: string) {}

  post(type: string, payload: unknown, createdAt = at(0)): void {
    this.events.push({ seq: (this.events.at(-1)?.seq ?? 0) + 1, type, payload, createdAt });
  }

  log(...lines: string[]): void {
    this.text += `${this.text ? '\n' : ''}${lines.map(line => `[${at(0)}] ${line}`).join('\n')}`;
  }

  private answer(url: URL): Answer {
    if (url.pathname === `/api/runs/${this.runId}/outputs`) return { status: 200, body: { success: true, data: { outputs: [] } } };
    if (url.pathname === `/api/runs/${this.runId}/events`) {
      const instead = this.eventAnswers.shift();
      if (instead) return instead;
      const after = Number(url.searchParams.get('after_seq'));
      const following = this.events.filter(event => event.seq > after);
      const events = following.slice(0, Math.min(this.pageLimit, Number(url.searchParams.get('limit'))));
      return { status: 200, body: { success: true, data: {
        events, nextAfterSeq: events.at(-1)?.seq ?? after, truncated: events.length < following.length,
      } } };
    }
    if (url.pathname !== `/api/runs/${this.runId}`) return { status: 404, body: { success: false, error: 'Not found' } };
    const from = Number(url.searchParams.get('logsFrom') ?? 0);
    return { status: 200, body: {
      id: this.runId, workflowId: 'wf', workflowContext: { schemaVersion: 1, workflowName: 'QC', executionNodeIds: ['reads', 'qc'] },
      createdAt: at(0), errorMessage: null, completedAt: null, durationMs: null, creditsUsed: null, outputLocation: null, mine: true,
      ...this.snapshot, logsLength: this.text.length,
      ...(url.searchParams.get('logs') === 'none' ? {} : { logs: this.text.slice(from) }),
    } };
  }

  readonly fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'https://website.test');
    this.requests.push(`${url.pathname.replace(`/api/runs/${this.runId}`, '')}${url.search}`);
    const { status, body, headers } = this.answer(url);
    return new Response(JSON.stringify(body ?? {}), { status, headers });
  });

  /** The requests since the last call. */
  asked(): string[] {
    return this.requests.splice(0);
  }
}

function run(runId: string, options?: RunRecord['options']): RunRecord {
  return {
    run_id: runId, workflow_id: 'wf', workflow_name: 'QC', status: 'pending', execution_plan: ['reads', 'qc'],
    node_statuses: [], node_outputs: {}, previews: {}, artifacts: {}, start_time: at(0), options,
  };
}

const recordOf = (runId: string) => getRuns().find(candidate => candidate.run_id === runId)!;
const steps = (runId: string) => Object.fromEntries(recordOf(runId).node_statuses.map(node => [node.node_id, node.status]));
const lines = () => { flushLogs(); return store.get(logsAtom).map(entry => [entry.node_id, entry.level, entry.message]); };
const toasts = (runId: string) => getNotificationsSnapshot().filter(item => item.id === runToastId(runId));

let pollers: { current: Map<string, () => void> };
function follow(website: Website): void {
  vi.stubGlobal('fetch', website.fetch);
  createCloudRunPoller({
    cloudRunPollers: pollers, cloudRunPollGeneration: { current: 0 }, setLogs, updateRun, addLog: appendLog, t, teamId: 'team',
  })(website.runId);
}
const settle = () => vi.advanceTimersByTimeAsync(0);
const nextPoll = () => vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS);

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(now);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  configureWebsiteApi(null);
  pollers = { current: new Map() };
});

afterEach(() => {
  for (const stop of pollers.current.values()) stop();
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(ownRunIdsAtom, new Set<string>());
  vi.clearAllTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('a run whose event log has its steps', () => {
  it('asks for the events after the last one received and never for the log text', async () => {
    const website = new Website('cloud');
    website.log('INFO: run started (2 nodes)', 'INFO: node Reads started [node:reads]');
    website.post('node_start', { node_id: 'reads', node_type: 'input_file', progress: '1/2', scope: 'outer' });
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    expect(website.asked()).toEqual(['/events?after_seq=0&limit=500', '?logs=none', '/events?after_seq=1&limit=500']);
    expect(steps('cloud')).toEqual({ reads: 'running' });

    website.post('node_complete', { node_id: 'reads', scope: 'outer' });
    website.post('node_start', { node_id: 'qc', node_type: 'fastqc', progress: '2/2', scope: 'outer' });
    await nextPoll();
    expect(website.asked()).toEqual(['?logs=none', '/events?after_seq=1&limit=500']);
    expect(steps('cloud')).toEqual({ reads: 'completed', qc: 'running' });

    await nextPoll();
    expect(website.asked()).toEqual(['?logs=none', '/events?after_seq=3&limit=500']);
  });

  it('ends in the store, the console and the run message as the same run on this computer does', async () => {
    const events: Array<[string, Record<string, unknown>]> = [
      ['node_start', { node_id: 'reads', node_type: 'input_file', progress: '1/2', timestamp: at(1) }],
      ['log', { node_id: 'reads', level: 'info', message: 'read 12 records', timestamp: at(2) }],
      ['node_complete', { node_id: 'reads', timestamp: at(3) }],
      ['node_start', { node_id: 'inner', node_type: 'trim', scope: 'subgraph', subgraph_path: 'qc', timestamp: at(4) }],
      ['node_start', { node_id: 'qc', node_type: 'fastqc', progress: '2/2', timestamp: at(4) }],
      ['node_error', { node_id: 'inner', scope: 'subgraph', subgraph_path: 'qc', error: 'bad quality line', timestamp: at(5) }],
      ['node_error', { node_id: 'qc', error: 'Execution failed for qc: bad quality line', timestamp: at(6) }],
      ['node_skip', { node_id: 'report', reason: 'skipped_cancelled', timestamp: at(6) }],
    ];
    const failure = { error: 'Execution failed for qc: bad quality line', timestamp: at(7) };

    const website = new Website('cloud');
    for (const [type, payload] of events) {
      const { level, message, node_id, timestamp } = payload;
      if (type === 'log') website.post('log', { lines: [{ ts: timestamp, level: String(level).toUpperCase(), message, node_id }] });
      else website.post(type, { ...payload, run_id: 'cloud', node_name: 'Its title' });
    }
    for (const id of ['cloud', 'local']) rememberOwnRun(id);
    setRuns([run('cloud', { cloud: true }), run('local')]);
    follow(website);
    await settle();
    website.snapshot = { status: 'failed', errorMessage: failure.error, completedAt: failure.timestamp };
    await nextPoll();

    let send: (message: unknown) => void = () => {};
    // The engine is asked for the stored run after the end; it says nothing here.
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
    const unbind = bindRunEvents(t, handler => { send = handler; return () => {}; });
    send({ type: 'queue_start', data: { run_id: 'local', timestamp: at(0) } });
    for (const [type, payload] of events) send({ type, data: { ...payload, run_id: 'local' } });
    send({ type: 'queue_error', data: { ...failure, run_id: 'local' } });
    unbind();

    const cloud = recordOf('cloud');
    const local = recordOf('local');
    expect(cloud.node_statuses).toEqual(local.node_statuses);
    expect(cloud.node_statuses.map(node => [node.node_id, node.status])).toEqual([['reads', 'completed'], ['qc', 'error'], ['report', 'skipped']]);
    expect([cloud.status, cloud.end_time, cloud.node_outputs]).toEqual([local.status, local.end_time, local.node_outputs]);
    const said = (runId: string) => store.get(logsAtom).filter(entry => entry.run_id === runId && entry.node_id !== 'cloud')
      .map(({ run_id: _run, ...entry }) => entry);
    flushLogs();
    expect(said('cloud')).toEqual(said('local').filter(entry => entry.message !== 'Run started'));
    const [cloudToast] = toasts('cloud');
    const [localToast] = toasts('local');
    expect(cloudToast.title).toBe('fastqc failed: bad quality line');
    expect([cloudToast.title, cloudToast.tone, cloudToast.actions.map(action => action.label)])
      .toEqual([localToast.title, localToast.tone, localToast.actions.map(action => action.label)]);
  });

  it('keeps the message of a completed run and never asks the engine on this computer about it', async () => {
    const website = new Website('cloud');
    website.post('node_start', { node_id: 'reads' });
    rememberOwnRun('cloud');
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    website.post('node_complete', { node_id: 'reads' });
    website.snapshot = { status: 'completed', completedAt: at(8), creditsUsed: 3, durationMs: 8000 };
    website.asked();
    await nextPoll();
    await vi.dynamicImportSettled();
    expect(website.asked()).toEqual(['?logs=none', '/events?after_seq=1&limit=500', '/outputs']);
    expect(recordOf('cloud')).toMatchObject({ status: 'completed', end_time: at(8), credits_used: 3, cloud_outputs: [] });
    // qc has no event of its end; the run completed, so it did.
    expect(steps('cloud')).toEqual({ reads: 'completed', qc: 'completed' });
    expect(toasts('cloud')).toHaveLength(1);
    expect(toasts('cloud')[0]).toMatchObject({ tone: 'success' });
    expect(pollers.current.size).toBe(0);
  });

  it('shows what the worker did before the first step, and each line of the steps once', async () => {
    const website = new Website('cloud');
    website.snapshot = { status: 'queued' };
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    website.snapshot = { status: 'running' };
    website.log('INFO: Installing 2 dependencies: fastqc, samtools');
    await nextPoll();
    website.log('INFO: Dependencies installed', 'INFO: run started (2 nodes)', 'INFO: node Reads started [node:reads]', 'INFO: read 12 records');
    // Its events arrive a moment after its lines.
    await nextPoll();
    expect(lines().map(([, , message]) => message)).toContain('node Reads started');
    expect(steps('cloud').reads).toBe('running');

    website.post('node_start', { node_id: 'reads', node_type: 'input_file', progress: '1/2' });
    website.post('log', { lines: [{ ts: at(1), level: 'WARN', message: 'read 12 records', node_id: 'reads' }] });
    await nextPoll();
    website.log('INFO: node Reads still running (1m)');
    await nextPoll();
    expect(lines().filter(([, , message]) => !/cloud|Cloud/.test(String(message)))).toEqual([
      ['cloud', 'info', 'Installing 2 dependencies: fastqc, samtools'],
      ['cloud', 'info', 'Dependencies installed'],
      ['reads', 'info', 'Node start [1/2] input_file'],
      ['reads', 'warn', 'read 12 records'],
    ]);
  });

  it.each([
    ['the end of the installation', ['INFO: Installing 1 dependencies: fastqc'], /^\?logsFrom=[1-9]\d*$/],
    ['a whole installation', [], /^\?logsFrom=0$/],
  ])('shows %s that came with the first step event', async (_what, before, asked) => {
    const website = new Website('cloud');
    if (before.length > 0) website.log(...before);
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    website.log('INFO: Dependencies installed', 'INFO: run started (2 nodes)', 'INFO: node Reads started [node:reads]');
    website.post('node_start', { node_id: 'reads', node_type: 'input_file', progress: '1/2' });
    website.asked();
    await nextPoll();
    // Only the text since the poll before, never the whole log.
    expect(website.asked()[1]).toMatch(asked);
    const messages = lines().map(([, , message]) => message);
    expect(messages).toContain('Dependencies installed');
    expect(messages).not.toContain('node Reads started');
    expect(messages).not.toContain('run started (2 nodes)');
    await nextPoll();
    expect(website.asked()).toEqual(['?logs=none', '/events?after_seq=1&limit=500']);
  });

  it('raises no message for a run that was over before it was followed', async () => {
    const website = new Website('cloud');
    website.post('node_start', { node_id: 'reads' });
    website.post('node_error', { node_id: 'reads', error: 'no such file' });
    website.snapshot = { status: 'failed', errorMessage: 'no such file', completedAt: at(-600) };
    rememberOwnRun('cloud');
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    expect(recordOf('cloud')).toMatchObject({ status: 'error', end_time: at(-600) });
    expect(steps('cloud')).toEqual({ reads: 'error' });
    expect(getNotificationsSnapshot()).toEqual([]);
    expect(runFeedback.phaseOf('cloud')).toBeUndefined();
  });

  it('says in the console that a run failed, as an error, when the website gives no reason', async () => {
    const website = new Website('cloud');
    website.post('node_start', { node_id: 'reads' });
    website.snapshot = { status: 'interrupted', completedAt: at(3) };
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    expect(lines().filter(([nodeId]) => nodeId === 'queue')).toEqual([['queue', 'error', 'Run finished (failed)']]);
  });

  it('closes an ended run only with its last events, and without them when they cannot be read', async () => {
    const website = new Website('cloud');
    website.post('node_start', { node_id: 'reads' });
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    website.post('node_error', { node_id: 'reads', error: 'no such file' });
    website.snapshot = { status: 'failed', errorMessage: 'no such file' };
    website.eventAnswers = [{ status: 503 }];
    await nextPoll();
    expect(recordOf('cloud').status).toBe('running');
    await nextPoll();
    expect(recordOf('cloud').status).toBe('error');
    expect(steps('cloud')).toEqual({ reads: 'error' });

    const silent = new Website('silent');
    silent.post('node_start', { node_id: 'reads' });
    setRuns([run('silent', { cloud: true })]);
    follow(silent);
    await settle();
    silent.snapshot = { status: 'cancelled' };
    silent.eventAnswers = Array.from({ length: 9 }, () => ({ status: 503 }));
    await nextPoll();
    await nextPoll();
    expect(recordOf('silent').status).toBe('running');
    await nextPoll();
    expect(recordOf('silent').status).toBe('cancelled');
    expect(recordOf('silent').node_statuses).toEqual([expect.objectContaining({ node_id: 'reads', status: 'skipped', skip_reason: 'cancelled' })]);
  });

  it('waits out the website\'s rate limit without losing or repeating an event', async () => {
    const website = new Website('cloud');
    website.post('node_start', { node_id: 'reads', node_type: 'input_file', progress: '1/2' });
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    website.post('node_complete', { node_id: 'reads' });
    website.eventAnswers = [{ status: 429, headers: { 'Retry-After': '25' } }];
    await nextPoll();
    website.asked();
    await nextPoll();
    await nextPoll();
    expect(website.asked()).toEqual([]);
    await nextPoll();
    expect(website.asked()).toEqual(['?logs=none', '/events?after_seq=1&limit=500']);
    expect(lines().filter(([nodeId]) => nodeId === 'reads').map(([, , message]) => message))
      .toEqual(['Node start [1/2] input_file', 'Node completed']);
  });
});

describe('many runs at once', () => {
  it.each([[RUNS_AT_FULL_PACE, 6], [2 * RUNS_AT_FULL_PACE, 3]])('polls each of %i runs %i times a minute', async (count, polls) => {
    const websites = Array.from({ length: count }, (_, index) => new Website(`cloud-${index}`));
    setRuns(websites.map(({ runId }) => run(runId, { cloud: true })));
    for (const website of websites) {
      website.post('node_start', { node_id: 'reads' });
      follow(website);
    }
    // One website answers for all of them.
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => websites
      .find(({ runId }) => new RegExp(`/runs/${runId}[/?]`).test(String(input)))!.fetch(input)));
    await settle();
    await nextPoll();
    for (const website of websites) website.asked();
    await vi.advanceTimersByTimeAsync(60_000);
    for (const website of websites) {
      expect(website.asked().filter(path => path === '?logs=none')).toHaveLength(polls);
    }
  });
});

describe('a run whose event log has no steps', () => {
  it('is followed by its log text when an older worker posted only log lines and failures', async () => {
    const website = new Website('cloud');
    website.log('INFO: run started (2 nodes)', 'INFO: node Reads started [node:reads]');
    website.post('log', { lines: [{ ts: at(0), level: 'INFO', message: 'from the event log', node_id: null }] });
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    expect(steps('cloud')).toEqual({ reads: 'running', qc: 'pending' });
    const held = website.text.length;
    website.log('ERROR: no such file [node:reads]');
    website.post('node_error', { node_id: 'reads', error: 'no such file' });
    website.asked();
    await nextPoll();
    expect(website.asked()).toEqual(['/events?after_seq=1&limit=500', `?logsFrom=${held}`]);
    expect(steps('cloud')).toEqual({ reads: 'error', qc: 'pending' });
    await nextPoll();
    website.asked();
    // It is known by now that no step event comes.
    await nextPoll();
    expect(website.asked()).toEqual([`?logsFrom=${website.text.length}`]);
    expect(lines().filter(([nodeId]) => nodeId === 'reads')).toEqual([
      ['reads', 'info', 'node Reads started'], ['reads', 'error', 'no such file'],
    ]);
    expect(lines().map(([, , message]) => message)).not.toContain('from the event log');
  });

  it('is followed by its log text on a website that does not answer the event log', async () => {
    const website = new Website('cloud');
    website.eventAnswers = Array.from({ length: 9 }, () => ({ status: 404 }));
    website.log('INFO: node Reads started [node:reads]', 'INFO: node Reads completed [node:reads]');
    website.snapshot = { status: 'completed', completedAt: at(5) };
    setRuns([run('cloud', { cloud: true })]);
    follow(website);
    await settle();
    expect(recordOf('cloud')).toMatchObject({ status: 'completed', end_time: at(5) });
    expect(steps('cloud')).toEqual({ reads: 'completed', qc: 'completed' });
  });
});

describe('reading the event log', () => {
  const signal = new AbortController().signal;
  const event = (seq: number): RunEvent => ({ seq, type: 'node_start', payload: { node_id: `n${seq}` }, createdAt: at(seq) });

  it('puts events in order and drops those it already has', async () => {
    const website = new Website('cloud');
    vi.stubGlobal('fetch', website.fetch);
    website.eventAnswers = [{ status: 200, body: { success: true, data: { events: [event(5), event(3), event(4), event(4), event(2)] } } }];
    const page = await pollRunEvents('cloud', 2, signal);
    expect(page.events.map(({ seq }) => seq)).toEqual([3, 4, 5]);
    expect(page).toMatchObject({ lastSeq: 5, more: false });
  });

  it('refuses an answer that is not a page of events', async () => {
    const website = new Website('cloud');
    vi.stubGlobal('fetch', website.fetch);
    website.eventAnswers = [{ status: 200, body: { success: true, data: { events: [{ seq: '1' }] } } }, { status: 200, body: {} }];
    await expect(pollRunEvents('cloud', 0, signal)).rejects.toMatchObject({ kind: 'invalid-response' });
    await expect(pollRunEvents('cloud', 0, signal)).rejects.toMatchObject({ kind: 'invalid-response' });
  });

  it('reads every page there is, a bounded number at a time', async () => {
    const website = new Website('cloud');
    vi.stubGlobal('fetch', website.fetch);
    website.pageLimit = 2;
    for (let index = 0; index < 2 * MAX_PAGES_PER_POLL + 3; index += 1) website.post('node_start', { node_id: `n${index}` });
    setRuns([run('cloud', { cloud: true })]);
    const ledger = createRunLedger('cloud');
    expect(await ledger.read(signal)).toBe(false);
    expect(website.asked()).toHaveLength(MAX_PAGES_PER_POLL);
    expect(await ledger.read(signal)).toBe(true);
    ledger.feed(t, true);
    expect(recordOf('cloud').node_statuses).toHaveLength(website.events.length);
  });

  it('keeps the pages that came before one that failed', async () => {
    const website = new Website('cloud');
    vi.stubGlobal('fetch', website.fetch);
    website.pageLimit = 1;
    website.post('node_start', { node_id: 'a' });
    website.post('node_start', { node_id: 'b' });
    setRuns([run('cloud', { cloud: true })]);
    const ledger = createRunLedger('cloud');
    const answer = website.fetch.getMockImplementation()!;
    website.fetch.mockImplementationOnce(answer).mockRejectedValueOnce(new TypeError('offline'));
    await expect(ledger.read(signal)).rejects.toMatchObject({ kind: 'network' });
    expect(await ledger.read(signal)).toBe(true);
    expect(website.asked()).toEqual(['/events?after_seq=0&limit=500', '/events?after_seq=1&limit=500']);
    ledger.feed(t, true);
    expect(Object.keys(steps('cloud'))).toEqual(['a', 'b']);
  });

  it('takes only step transitions and log lines, under the id of the run that is followed', () => {
    const frames = (type: string, payload: unknown) => toLocalEvents('cloud', { seq: 1, type, payload, createdAt: at(1) });
    expect(frames('node_complete', { node_id: 'a', run_id: 'another', scope: 'subgraph', subgraph_path: 'x' })).toEqual([
      { type: 'node_complete', data: { node_id: 'a', run_id: 'cloud', scope: 'subgraph', subgraph_path: 'x', timestamp: at(1) } },
    ]);
    expect(frames('log', { lines: [{ ts: at(0), level: 'ERROR', message: 'x', node_id: null }, null, { message: '' }] })).toEqual([
      { type: 'log', data: { run_id: 'cloud', node_id: 'cloud', level: 'error', message: 'x', timestamp: at(0) } },
    ]);
    for (const type of ['complete', 'cancelled', 'queue_clear', 'queue_finish', 'snapshot', 'node_retry', 'run_submission_context']) {
      expect(frames(type, { node_id: 'a', run_id: 'cloud' })).toEqual([]);
    }
    expect(frames('node_start', null)).toEqual([]);
    expect(frames('log', { lines: 'none' })).toEqual([]);
  });

  it('says how long a step took only when its start and end were stored apart', async () => {
    const website = new Website('cloud');
    vi.stubGlobal('fetch', website.fetch);
    website.post('node_start', { node_id: 'quick' }, at(1));
    website.post('node_complete', { node_id: 'quick' }, at(1));
    website.post('node_start', { node_id: 'slow' }, at(1));
    website.post('node_complete', { node_id: 'slow' }, at(9));
    website.post('node_start', { node_id: 'going' }, at(9));
    setRuns([run('cloud', { cloud: true })]);
    const ledger = createRunLedger('cloud');
    await ledger.read(signal);
    ledger.feed(t, true);
    expect(recordOf('cloud').node_statuses).toEqual([
      { node_id: 'quick', status: 'completed', ended_at: at(1) },
      { node_id: 'slow', status: 'completed', started_at: at(1), ended_at: at(9) },
      { node_id: 'going', status: 'running', started_at: at(9) },
    ]);
  });
});

describe('the steps an ended run left open', () => {
  const open = () => setRuns([{ ...run('cloud', { cloud: true }), node_statuses: [
    { node_id: 'reads', status: 'running', started_at: at(1) }, { node_id: 'later', status: 'pending' },
  ] }]);

  it('names the step at work as the one that failed when no step has the error', () => {
    open();
    settleOpenSteps('cloud', 'error', ['reads', 'qc'], at(9), 'The run reached its maximum runtime and was stopped.');
    expect(recordOf('cloud').node_statuses).toEqual([
      { node_id: 'reads', status: 'error', started_at: at(1), ended_at: at(9), error: 'The run reached its maximum runtime and was stopped.' },
    ]);
  });

  it('ends it with the run when another step failed', () => {
    open();
    updateRun('cloud', { node_statuses: [{ node_id: 'qc', status: 'error', error: 'bad' }] });
    settleOpenSteps('cloud', 'error', ['reads', 'qc'], at(9), 'bad');
    expect(steps('cloud')).toEqual({ reads: 'skipped', qc: 'error' });
  });
});

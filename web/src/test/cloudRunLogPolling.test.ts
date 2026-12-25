import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunSnapshot } from '@bionodulo/contract';
import {
  createCloudLogFollower,
  createCloudRunPoller,
  LOG_OVERLAP_CHARS,
  LOG_TRUNCATION_LINE,
} from '../features/runs/pollCloudRun';
import i18n from '../i18n';
import type { LogEntry, RunRecord } from '../types';
import { CLOUD_RUN_POLL_VISIBLE_MS } from '../utils/pollingPolicy';

const mocks = vi.hoisted(() => ({ getCloudRunForPolling: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  getCloudRunForPolling: mocks.getCloudRunForPolling,
  // The event log of a worker older than step events: the run is followed by its log text.
  getRunEventPage: async () => ({ events: [] }),
}));
vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));

/** The website's cap of a stored run log, in code points. */
const LOG_CAP_CHARS = 1_048_576;

/**
 * The website's rule for a run's stored log and GET /api/runs/{id}: a batch is
 * appended after a newline; past the cap the head is dropped at a line boundary
 * behind one truncation line; logsFrom answers the text after the offset, or
 * the whole text with logsReset when the offset is past the end or the head was
 * dropped. `legacy` is a website from before logsFrom: it always answers the
 * whole text and no logsLength.
 */
class ServerLog {
  stored = '';
  legacy = false;
  constructor(readonly cap = LOG_CAP_CHARS) {}

  append(lines: readonly string[]): void {
    const joined = this.stored ? `${this.stored}\n${lines.join('\n')}` : lines.join('\n');
    const chars = Array.from(joined);
    if (chars.length <= this.cap) { this.stored = joined; return; }
    const windowChars = this.cap - LOG_TRUNCATION_LINE.length;
    const window = chars.slice(chars.length - windowChars);
    const newline = window.indexOf('\n');
    const kept = newline >= 0 ? window.slice(newline + 1) : chars.slice(chars.length - (windowChars - 1));
    this.stored = `${LOG_TRUNCATION_LINE}\n${kept.join('')}`;
  }

  answer(logsFrom: number | undefined): RunSnapshot {
    const base: RunSnapshot = {
      id: 'run-a', workflowId: 'wf', status: 'running', logs: this.stored, workflowContext: null,
      createdAt: new Date().toISOString(), errorMessage: null, completedAt: null,
      durationMs: null, creditsUsed: null, outputLocation: null,
    };
    if (this.legacy) return base;
    if (logsFrom === undefined) return { ...base, logsLength: this.stored.length, logsReset: false };
    if (logsFrom > this.stored.length || this.stored.startsWith(`${LOG_TRUNCATION_LINE}\n`)) {
      return { ...base, logsLength: this.stored.length, logsReset: true };
    }
    return { ...base, logs: this.stored.slice(logsFrom), logsLength: this.stored.length, logsReset: false };
  }

  /** The worker lines the server still holds, as the console shows them. */
  heldLines(): string[] {
    return this.stored.split('\n').filter(line => line !== LOG_TRUNCATION_LINE).map(message);
  }
}

let serial = 0;
/** Worker lines with a unique, ordered number; `fill` makes them longer. */
function workerLines(count: number, fill = 'aligned reads chunk'): string[] {
  return Array.from({ length: count }, () => {
    serial += 1;
    return `[2026-11-24T10:00:00.000Z] INFO: line-${String(serial).padStart(7, '0')} ${fill}`;
  });
}
const message = (line: string) => /^\[.*?\]\s+\w+:\s+([\s\S]*)$/.exec(line)?.[1] ?? line;

function harness(server: ServerLog) {
  let consoleLines: LogEntry[] = [];
  const addLog = vi.fn((entry: LogEntry) => { consoleLines.push(entry); });
  const setLogs = vi.fn((update: (previous: LogEntry[]) => LogEntry[]) => { consoleLines = update(consoleLines); });
  const record: Partial<RunRecord> = { run_id: 'run-a' };
  const updateRun = vi.fn((_id: string, patch: Partial<RunRecord>) => Object.assign(record, patch));
  const requested: Array<number | undefined> = [];
  mocks.getCloudRunForPolling.mockReset().mockImplementation(async (_runId: string, _signal: AbortSignal, logsFrom?: number) => {
    requested.push(logsFrom);
    return server.answer(logsFrom);
  });
  let pollers = { current: new Map<string, () => void>() };
  const open = () => {
    pollers = { current: new Map<string, () => void>() };
    createCloudRunPoller({ cloudRunPollers: pollers, cloudRunPollGeneration: { current: 0 },
      setLogs, updateRun, addLog, t: i18n.getFixedT('en'), teamId: 'team-a' })('run-a');
  };
  const close = () => { for (const stop of pollers.current.values()) stop(); pollers.current.clear(); };
  /** The worker lines the console shows for the run, in order. */
  const shown = () => consoleLines.filter(entry => entry.node_id !== 'engine' && /^line-|^\[earlier/.test(entry.message))
    .map(entry => entry.message);
  return { open, close, shown, addLog, setLogs, requested, record, entries: () => consoleLines,
    setConsole: (entries: LogEntry[]) => { consoleLines = entries; } };
}

const nextPoll = () => vi.advanceTimersByTimeAsync(CLOUD_RUN_POLL_VISIBLE_MS);

/** Every line the server holds is shown once, in order, at the end of what the console shows. */
function expectFollowing(shownLines: string[], server: ServerLog): void {
  const held = server.heldLines();
  const workers = shownLines.filter(line => line !== LOG_TRUNCATION_LINE);
  expect(new Set(workers).size).toBe(workers.length);
  expect(workers.slice(-held.length)).toEqual(held);
  const numbers = workers.map(line => Number(/^line-(\d+)/.exec(line)?.[1]));
  for (let index = 1; index < numbers.length; index += 1) expect(numbers[index]).toBeGreaterThan(numbers[index - 1]);
  for (let index = 1; index < shownLines.length; index += 1) {
    expect(shownLines[index] === LOG_TRUNCATION_LINE && shownLines[index - 1] === LOG_TRUNCATION_LINE).toBe(false);
  }
}

beforeEach(() => {
  serial = 0;
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse('2026-11-24T10:00:00Z'));
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
});
afterEach(() => { vi.clearAllTimers(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe('following a cloud run log by offset', () => {
  it('asks from offset 0, then from the stored length, and appends only the new text below the cap', async () => {
    const server = new ServerLog();
    const h = harness(server);
    server.append(workerLines(3));
    h.open(); await vi.advanceTimersByTimeAsync(0);
    expect(h.requested).toEqual([0]);
    expect(h.shown()).toEqual(server.heldLines());
    const lengthAfterFirst = server.stored.length;
    server.append(workerLines(2));
    h.addLog.mockClear();
    await nextPoll();
    expect(h.requested).toEqual([0, lengthAfterFirst]);
    expect(h.addLog.mock.calls.map(([entry]) => entry.message)).toEqual(server.heldLines().slice(3));
    expectFollowing(h.shown(), server);
    h.close();
  });

  it('keeps following when the log crosses the cap, and through forty polls at the cap', async () => {
    const server = new ServerLog();
    const h = harness(server);
    server.append(workerLines(9_000));
    h.open(); await vi.advanceTimersByTimeAsync(0);
    // Grow past 1 MiB in a few polls, then stay at the cap.
    for (const count of [4_000, 2_000, 1_500]) { server.append(workerLines(count)); await nextPoll(); }
    expect(server.stored.startsWith(`${LOG_TRUNCATION_LINE}\n`)).toBe(true);
    expectFollowing(h.shown(), server);
    let seed = 7;
    for (let poll = 0; poll < 40; poll += 1) {
      seed = (seed * 48_271) % 2_147_483_647;
      const count = 1 + (seed % 500);
      const before = h.addLog.mock.calls.length;
      server.append(workerLines(count));
      await nextPoll();
      // One poll hands on exactly the lines that are new.
      expect(h.addLog.mock.calls.slice(before).map(([entry]) => entry.message)).toEqual(server.heldLines().slice(-count));
      expect(h.requested.at(-1)).toBeGreaterThan(0);
    }
    expectFollowing(h.shown(), server);
    expect(h.shown().filter(line => line === LOG_TRUNCATION_LINE)).toHaveLength(0);
    h.close();
    // Every poll at the cap builds, cuts and reads a whole log of 1 MiB: seconds of work, and
    // many times that on a busy computer. The limit only ends a run that hangs.
  }, 180_000);

  it('does not touch the console when a capped log has not changed', async () => {
    const server = new ServerLog();
    const h = harness(server);
    server.append(workerLines(16_000));
    expect(server.stored.startsWith(`${LOG_TRUNCATION_LINE}\n`)).toBe(true);
    h.open(); await vi.advanceTimersByTimeAsync(0);
    const calls = h.addLog.mock.calls.length;
    const setLogsCalls = h.setLogs.mock.calls.length;
    await nextPoll(); await nextPoll();
    expect(h.addLog.mock.calls.length).toBe(calls);
    expect(h.setLogs.mock.calls.length).toBe(setLogsCalls);
    h.close();
  });

  it('marks the gap once when more than a whole stored window went by between two polls', async () => {
    const server = new ServerLog(20_000);
    const h = harness(server);
    server.append(workerLines(100));
    const firstHeld = server.heldLines();
    h.open(); await vi.advanceTimersByTimeAsync(0);
    server.append(workerLines(1_000));
    await nextPoll();
    const shown = h.shown();
    const gap = shown.indexOf(LOG_TRUNCATION_LINE);
    expect(shown.slice(0, gap)).toEqual(firstHeld);
    expect(shown.slice(gap + 1)).toEqual(server.heldLines());
    expect(shown.filter(line => line === LOG_TRUNCATION_LINE)).toHaveLength(1);
    // The next poll continues from the join, without a second marker.
    server.append(workerLines(5));
    await nextPoll();
    expectFollowing(h.shown(), server);
    expect(h.shown().filter(line => line === LOG_TRUNCATION_LINE)).toHaveLength(1);
    h.close();
  });

  it('shows the lines that survive a gap of just under a whole window once, without a gap marker', async () => {
    const cap = 20_000;
    let checked = 0;
    for (let survivors = 1; survivors <= 30; survivors += 1) {
      serial = 0;
      const server = new ServerLog(cap);
      const h = harness(server);
      server.append(workerLines(250));
      h.open(); await vi.advanceTimersByTimeAsync(0);
      const before = server.stored;
      const firstHeld = server.heldLines();
      // Every line has the same length, so a window holds a known number of whole lines.
      const lineChars = before.indexOf('\n') + 1;
      const windowLines = Math.floor((cap - LOG_TRUNCATION_LINE.length - 1) / lineChars);
      server.append(workerLines(windowLines - survivors));
      const held = server.heldLines();
      const kept = held.filter(line => firstHeld.includes(line));
      // The gap is in the band where part of the received end survives but not all of it.
      expect(server.stored.startsWith(`${LOG_TRUNCATION_LINE}\n`)).toBe(true);
      expect(server.stored.includes(before.slice(-LOG_OVERLAP_CHARS))).toBe(false);
      expect(kept.length).toBeGreaterThan(0);
      expect(kept).toEqual(firstHeld.slice(-kept.length));
      await nextPoll();
      expectFollowing(h.shown(), server);
      expect(h.shown()).toEqual([...firstHeld, ...held.slice(kept.length)]);
      expect(h.shown().filter(line => line === LOG_TRUNCATION_LINE)).toHaveLength(0);
      // The next poll continues from the join.
      server.append(workerLines(5));
      await nextPoll();
      expectFollowing(h.shown(), server);
      expect(h.shown().filter(line => line === LOG_TRUNCATION_LINE)).toHaveLength(0);
      h.close();
      checked += 1;
    }
    expect(checked).toBe(30);
    // Thirty runs followed one after the other; the limit only ends one that hangs.
  }, 60_000);

  it('starts at an already capped log after a reload, keeping the editor\'s own lines', async () => {
    const server = new ServerLog(20_000);
    const h = harness(server);
    server.append(workerLines(1_000));
    h.setConsole([
      { run_id: 'run-a', node_id: 'engine', level: 'info', message: 'Run submitted to the cloud', timestamp: '' },
      { run_id: 'run-a', node_id: 'cloud', level: 'info', message: 'line-0000001 from before the reload', timestamp: '' },
    ]);
    h.open(); await vi.advanceTimersByTimeAsync(0);
    expect(h.requested).toEqual([0]);
    expect(h.entries()[0].message).toBe('Run submitted to the cloud');
    expect(h.shown()).toEqual([LOG_TRUNCATION_LINE, ...server.heldLines()]);
    server.append(workerLines(40));
    await nextPoll();
    expectFollowing(h.shown(), server);
    // Reloading again in the middle starts over from the same server text.
    h.close();
    h.open(); await vi.advanceTimersByTimeAsync(0);
    expect(h.shown()).toEqual([LOG_TRUNCATION_LINE, ...server.heldLines()]);
    h.close();
  });

  it('joins on multi-byte text at the cut and at the overlap boundary', async () => {
    const server = new ServerLog(20_000);
    const h = harness(server);
    server.append(workerLines(50, '🧬🧪 reads ✓ 鉴定'));
    h.open(); await vi.advanceTimersByTimeAsync(0);
    for (let poll = 0; poll < 12; poll += 1) {
      server.append(workerLines(7 + poll * 13, poll % 2 ? '🧬'.repeat(9) : `x${'🧪'.repeat(5)}`));
      await nextPoll();
      expectFollowing(h.shown(), server);
    }
    expect(server.stored.length).toBeGreaterThan(20_000);
    expect(h.shown().filter(line => line === LOG_TRUNCATION_LINE)).toHaveLength(0);
    h.close();
  });

  it('keeps the old rule against a website without logsLength', async () => {
    const server = new ServerLog();
    server.legacy = true;
    const h = harness(server);
    server.append(workerLines(3));
    h.open(); await vi.advanceTimersByTimeAsync(0);
    const firstLength = server.stored.length;
    server.append(workerLines(2));
    h.addLog.mockClear();
    await nextPoll();
    expect(h.requested).toEqual([0, firstLength]);
    expect(h.addLog.mock.calls.map(([entry]) => entry.message)).toEqual(server.heldLines().slice(3));
    h.addLog.mockClear();
    await nextPoll();
    expect(h.addLog).not.toHaveBeenCalled();
    expectFollowing(h.shown(), server);
    h.close();
  });

  it('neither loses nor repeats lines across a rate-limited poll', async () => {
    const { CloudRunPollingError } = await vi.importActual<typeof import('../api/website')>('../api/website');
    const server = new ServerLog(20_000);
    const h = harness(server);
    server.append(workerLines(200));
    h.open(); await vi.advanceTimersByTimeAsync(0);
    const answer = mocks.getCloudRunForPolling.getMockImplementation()!;
    mocks.getCloudRunForPolling.mockImplementationOnce(async () => {
      throw new CloudRunPollingError('http', 429, 25_000);
    });
    server.append(workerLines(120));
    await nextPoll();
    server.append(workerLines(120));
    await nextPoll(); await nextPoll();
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledTimes(2);
    server.append(workerLines(120));
    mocks.getCloudRunForPolling.mockImplementation(answer);
    await nextPoll();
    expect(mocks.getCloudRunForPolling).toHaveBeenCalledTimes(3);
    expectFollowing(h.shown(), server);
    h.close();
  });

  it('records worker progress once seen, even when later answers carry no new text', async () => {
    const server = new ServerLog();
    const h = harness(server);
    server.append(['[2026-11-24T10:00:00.000Z] INFO: line-0000001 started [node:first]']);
    h.open(); await vi.advanceTimersByTimeAsync(0);
    await nextPoll(); await nextPoll(); await nextPoll(); await nextPoll();
    const waiting = h.addLog.mock.calls.filter(([entry]) => /Waiting for the first/.test(entry.message));
    expect(waiting).toHaveLength(0);
    expect(h.addLog.mock.calls.filter(([entry]) => /streaming live progress/.test(entry.message))).toHaveLength(1);
    h.close();
  });
});

describe('the log follower', () => {
  it('finds the overlap when the kept end starts inside a surrogate pair', () => {
    const follower = createCloudLogFollower();
    const first = `head\n${'🧬'.repeat(LOG_OVERLAP_CHARS)}`;
    expect(follower.take({ logs: first, logsLength: first.length, logsReset: false })).toBe(first);
    const resent = `${LOG_TRUNCATION_LINE}\n${first.slice(-(LOG_OVERLAP_CHARS + 1))}\nnext line`;
    expect(follower.take({ logs: resent, logsLength: resent.length, logsReset: true })).toBe('\nnext line');
    expect(follower.offset).toBe(resent.length);
  });

  it('continues after the surviving part of the received end when the cut fell inside it', () => {
    const follower = createCloudLogFollower();
    const first = Array.from({ length: 100 }, (_, index) => `line ${String(index).padStart(3, '0')} ${'r'.repeat(40)}`).join('\n');
    follower.take({ logs: first, logsLength: first.length, logsReset: false });
    const surviving = first.slice(first.indexOf('line 090'));
    const resent = `${LOG_TRUNCATION_LINE}\n${surviving}\nnext 1\nnext 2`;
    expect(follower.take({ logs: resent, logsLength: resent.length, logsReset: true })).toBe('\nnext 1\nnext 2');
    // A window that starts with a line equal to a received one but not followed by a join is a gap.
    const follower2 = createCloudLogFollower();
    follower2.take({ logs: 'a\nb\nc', logsLength: 5, logsReset: false });
    const gap = `${LOG_TRUNCATION_LINE}\ncd\ne`;
    expect(follower2.take({ logs: gap, logsLength: gap.length, logsReset: true })).toBe(gap);
  });

  it('does not add a second truncation line before a whole text that starts with one', () => {
    const follower = createCloudLogFollower();
    follower.take({ logs: 'a\nb', logsLength: 3, logsReset: false });
    const resent = `${LOG_TRUNCATION_LINE}\nx\ny`;
    expect(follower.take({ logs: resent, logsLength: resent.length, logsReset: true })).toBe(resent);
    expect(follower.take({ logs: 'z', logsLength: 99, logsReset: true })).toBe(`${LOG_TRUNCATION_LINE}\nz`);
  });

  it('answers nothing for a snapshot without log text', () => {
    const follower = createCloudLogFollower();
    expect(follower.take({ logs: undefined as unknown as string, logsLength: 10 })).toBe('');
    expect(follower.offset).toBe(0);
  });
});

describe('the run snapshot request', () => {
  it('sends logsFrom and refuses a malformed logsLength', async () => {
    const actual = await vi.importActual<typeof import('../api/website')>('../api/website');
    const { configureWebsiteApi } = await import('../api/session');
    configureWebsiteApi(null);
    const body = { id: 'run-a', status: 'running', logs: 'x', logsLength: 1, logsReset: true, createdAt: null,
      errorMessage: null, completedAt: null, creditsUsed: null, durationMs: null, outputLocation: null };
    const fetchMock = vi.fn().mockImplementation(async () => ({ ok: true, json: async () => body }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await expect(actual.getCloudRunForPolling('run-a', new AbortController().signal, 1234))
        .resolves.toMatchObject({ logs: 'x', logsLength: 1, logsReset: true });
      expect(fetchMock).toHaveBeenCalledWith('/api/runs/run-a?logsFrom=1234', expect.anything());
      body.logsLength = -1;
      await expect(actual.getCloudRunForPolling('run-a', new AbortController().signal, 0))
        .rejects.toMatchObject({ kind: 'invalid-response' });
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

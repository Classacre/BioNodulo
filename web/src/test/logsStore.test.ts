import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  MAX_LOGS, appendHistoryLogs, appendLog, flushLogs, indexLogs, logSeqAtom, logsAtom, setLogs,
} from '../state/logs';
import type { LogEntry } from '../types';

const store = getDefaultStore();

function line(message: string, patch: Partial<LogEntry> = {}): LogEntry {
  return { run_id: 'run', node_id: 'node', level: 'info', message, timestamp: '2026-11-12T00:00:00Z', ...patch };
}

describe('log buffer', () => {
  let frames: FrameRequestCallback[];

  beforeEach(() => {
    vi.useFakeTimers();
    frames = [];
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => frames.push(callback));
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    setLogs([]);
  });

  afterEach(() => {
    flushLogs();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('commits every line appended before the next frame in one write', () => {
    const writes = vi.fn();
    const stop = store.sub(logsAtom, writes);
    for (let i = 0; i < 50; i += 1) appendLog(line(`line ${i}`));
    expect(writes).not.toHaveBeenCalled();
    expect(frames).toHaveLength(1);
    frames[0](0);
    expect(writes).toHaveBeenCalledTimes(1);
    expect(store.get(logsAtom).map(entry => entry.message)).toEqual(Array.from({ length: 50 }, (_, i) => `line ${i}`));
    stop();
  });

  it('still commits when no frame runs, as in a hidden tab', () => {
    appendLog(line('background'));
    vi.advanceTimersByTime(250);
    expect(store.get(logsAtom).map(entry => entry.message)).toEqual(['background']);
  });

  it('keeps only the newest lines once the cap is reached, for live and history lines', () => {
    setLogs(Array.from({ length: MAX_LOGS }, (_, i) => line(`old ${i}`)));
    appendLog(line('live'));
    flushLogs();
    const logs = store.get(logsAtom);
    expect(logs).toHaveLength(MAX_LOGS);
    expect(logs[0].message).toBe('old 1');
    expect(logs.at(-1)?.message).toBe('live');

    appendHistoryLogs([line('history a'), line('history b')]);
    expect(store.get(logsAtom)).toHaveLength(MAX_LOGS);
    expect(store.get(logsAtom).slice(-3).map(entry => entry.message)).toEqual(['live', 'history a', 'history b']);
  });

  it('applies lines still waiting for a frame before an edit of the buffer', () => {
    appendLog(line('pending', { run_id: 'cloud-run' }));
    setLogs(previous => previous.filter(entry => entry.run_id !== 'cloud-run'));
    expect(store.get(logsAtom)).toEqual([]);
  });

  it('counts writes, also when a full buffer keeps its length', () => {
    setLogs(Array.from({ length: MAX_LOGS }, (_, i) => line(`old ${i}`)));
    const before = store.get(logSeqAtom);
    appendLog(line('a'));
    flushLogs();
    appendLog(line('b'));
    flushLogs();
    expect(store.get(logsAtom)).toHaveLength(MAX_LOGS);
    expect(store.get(logSeqAtom)).toBe(before + 2);
  });
});

describe('log index', () => {
  it('groups display lines by run then node and folds solver lines into the line before', () => {
    const logs = [
      line('start', { run_id: 'r1', node_id: 'a' }),
      line('[solver] step 1', { run_id: 'r1', node_id: 'a' }),
      line('[solver] step 2', { run_id: 'r1', node_id: 'a' }),
      line('done', { run_id: 'r1', node_id: 'a', level: 'success' }),
      line('boom', { run_id: 'r1', node_id: 'b', level: 'error' }),
      line('install', { run_id: 'install-pixi', node_id: 'host' }),
    ];
    const index = indexLogs(logs);
    expect(index.hostCount).toBe(4);
    expect(index.solverCount).toBe(2);
    expect(index.runs.map(run => [run.runId, run.lineCount, run.nodes.map(node => node.nodeId)])).toEqual([
      ['r1', 3, ['a', 'b']],
      ['install-pixi', 1, ['host']],
    ]);
    const [nodeA, nodeB] = index.runs[0].nodes;
    expect(nodeA.lines.map(view => [view.entry.message, view.detail])).toEqual([
      ['start', 'step 1\nstep 2'],
      ['done', undefined],
    ]);
    expect(nodeA).toMatchObject({ finished: true, failed: false });
    expect(nodeB).toMatchObject({ finished: true, failed: true });
    expect(index.runs[1].nodes[0]).toMatchObject({ finished: false, failed: false });
    expect(index.byNode.get('a')?.map(entry => entry.message)).toEqual(['start', '[solver] step 1', '[solver] step 2', 'done']);
  });

  it('keeps a line key when older lines are trimmed from the buffer', () => {
    const logs = [line('one'), line('two'), line('three')];
    const before = indexLogs(logs).runs[0].nodes[0].lines;
    const after = indexLogs(logs.slice(1)).runs[0].nodes[0].lines;
    expect(after.map(view => view.key)).toEqual(before.slice(1).map(view => view.key));
  });

  it('files lines without ids under unknown', () => {
    const index = indexLogs([{ level: 'info', message: 'bare', timestamp: '' } as unknown as LogEntry]);
    expect(index.runs[0].runId).toBe('unknown');
    expect(index.runs[0].nodes[0].nodeId).toBe('unknown');
    expect(index.byNode.size).toBe(0);
  });
});

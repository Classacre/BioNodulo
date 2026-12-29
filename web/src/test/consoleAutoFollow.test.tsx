import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LogEntry, RunRecord } from '../types';
import { logsAtom } from '../state/logs';
import { runsAtom } from '../state/runs';

const apiMocks = vi.hoisted(() => ({ apiGet: vi.fn(), apiGetText: vi.fn() }));
vi.mock('../api/client', () => apiMocks);

// The editor keeps at most this many lines (appendLog drops the oldest).
const MAX_LOGS = 5000;

function line(index: number): LogEntry {
  return { run_id: 'run-long', node_id: 'aligner', level: 'info', message: `line ${index}`, timestamp: '2026-11-11T00:00:00Z' };
}

function runRecord(run_id: string): RunRecord {
  return { run_id, status: 'completed', workflow_name: run_id, node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {} };
}

beforeEach(async () => {
  apiMocks.apiGet.mockReset();
  apiMocks.apiGet.mockResolvedValue({});
  apiMocks.apiGetText.mockReset();
  apiMocks.apiGetText.mockResolvedValue('<p>report</p>');
  const { setLanguage } = await import('../i18n');
  await setLanguage('en');
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('console auto-follow', () => {
  it('keeps scrolling to new output after the buffer reaches its cap', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const store = createStore();
    let logs = Array.from({ length: MAX_LOGS }, (_, index) => line(index));
    store.set(logsAtom, logs);
    let contentHeight = 10_000;
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(() => contentHeight);
    const { container } = render(
      <Provider store={store}><BottomConsole onClose={() => undefined} /></Provider>,
    );
    const body = container.querySelector<HTMLElement>('.console-body')!;
    expect(body.scrollTop).toBe(10_000);

    for (const next of [MAX_LOGS, MAX_LOGS + 1]) {
      contentHeight += 20;
      logs = [...logs.slice(1), line(next)];
      expect(logs).toHaveLength(MAX_LOGS);
      act(() => store.set(logsAtom, logs));
      expect(body.scrollTop).toBe(contentHeight);
    }
  });

  it('does not pull the view down while the user reads older output', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const store = createStore();
    store.set(logsAtom, [line(0), line(1)]);
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(2_000);
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(200);
    const { container } = render(
      <Provider store={store}><BottomConsole onClose={() => undefined} /></Provider>,
    );
    const body = container.querySelector<HTMLElement>('.console-body')!;
    body.scrollTop = 100;
    fireEvent.scroll(body);
    act(() => store.set(logsAtom, [line(0), line(1), line(2)]));
    expect(body.scrollTop).toBe(100);
    // Scrolled, the top line fades out under the header (styles/console.css); at the top, nothing fades.
    expect(body).toHaveAttribute('data-scrolled');
    body.scrollTop = 0;
    fireEvent.scroll(body);
    expect(body).not.toHaveAttribute('data-scrolled');
  });
});

describe('a run that starts', () => {
  function lineOf(run_id: string, index: number, timestamp: string): LogEntry {
    return { run_id, node_id: 'aligner', level: 'info', message: `${run_id} line ${index}`, timestamp };
  }
  function started(run_id: string, start_time: string, status: RunRecord['status']): RunRecord {
    return { ...runRecord(run_id), status, start_time };
  }
  // jsdom lays nothing out: the log is 2000 px high in a 200 px view, and the
  // group of run-2 ends 600 px down, so following it rests at 400.
  function layOut() {
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(2_000);
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(200);
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
      return this.dataset.runId === 'run-2' ? 600 : 0;
    });
  }
  async function consoleWithOneRun() {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const store = createStore();
    store.set(runsAtom, [started('run-1', '2026-11-24T08:00:00Z', 'error')]);
    store.set(logsAtom, [lineOf('run-1', 0, '2026-11-24T08:00:01Z'), lineOf('run-1', 1, '2026-11-24T08:00:02Z')]);
    layOut();
    const { container } = render(<Provider store={store}><BottomConsole onClose={() => undefined} /></Provider>);
    const body = container.querySelector<HTMLElement>('.console-body')!;
    const toggle = (runId: string) => container.querySelector(`[data-run-id="${runId}"] .console-log-group-toggle`);
    const startSecondRun = () => act(() => {
      store.set(runsAtom, [started('run-2', '2026-11-24T08:10:00Z', 'running'), ...store.get(runsAtom)]);
      store.set(logsAtom, [...store.get(logsAtom), lineOf('run-2', 0, '2026-11-24T08:10:01Z')]);
    });
    const anotherLine = (index: number) => act(() => {
      store.set(logsAtom, [...store.get(logsAtom), lineOf('run-2', index, '2026-11-24T08:10:05Z')]);
    });
    return { container, body, toggle, startSecondRun, anotherLine };
  }

  it('keeps the view where the user scrolled to and the run they read open, until they follow again', async () => {
    const view = await consoleWithOneRun();
    // The user scrolls up into run-1's lines: the view stops following.
    view.body.scrollTop = 900;
    fireEvent.scroll(view.body);

    view.startSecondRun();
    expect(view.body.scrollTop).toBe(900);
    expect(view.toggle('run-1')).toHaveAttribute('aria-expanded', 'true');
    expect(view.container.querySelectorAll('[data-run-id="run-1"] .console-log-line')).toHaveLength(2);
    // The new run is listed first and open, without taking the view.
    expect(view.container.querySelector('.console-log-group')).toHaveAttribute('data-run-id', 'run-2');
    expect(view.toggle('run-2')).toHaveAttribute('aria-expanded', 'true');
    view.anotherLine(1);
    expect(view.body.scrollTop).toBe(900);

    // Back at the newest output, the user follows it again; run-1 stays open.
    view.body.scrollTop = 390;
    fireEvent.scroll(view.body);
    view.anotherLine(2);
    expect(view.body.scrollTop).toBe(400);
    expect(view.toggle('run-1')).toHaveAttribute('aria-expanded', 'true');
  });

  it('is followed when the user was following', async () => {
    const view = await consoleWithOneRun();
    expect(view.body.scrollTop).toBe(2_000);

    view.startSecondRun();
    expect(view.body.scrollTop).toBe(400);
    expect(view.toggle('run-2')).toHaveAttribute('aria-expanded', 'true');
    expect(view.toggle('run-1')).toHaveAttribute('aria-expanded', 'false');
  });
});

describe('console report selection', () => {
  it('moves off a run that was deleted from history', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const store = createStore();
    store.set(runsAtom, [runRecord('run-a'), runRecord('run-b')]);
    render(
      <Provider store={store}><BottomConsole onClose={() => undefined} /></Provider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Report' }));
    await waitFor(() => expect(apiMocks.apiGetText).toHaveBeenCalledWith('/api/runs/run-a/report'));

    act(() => store.set(runsAtom, [runRecord('run-b')]));

    await waitFor(() => expect(apiMocks.apiGetText).toHaveBeenLastCalledWith('/api/runs/run-b/report'));
  });
});

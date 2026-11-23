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

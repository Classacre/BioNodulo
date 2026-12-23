// The log line a person reads stays where it is when lines appear above it,
// in an engine that does not see to that itself (WebKit: the desktop app on
// macOS and Linux). jsdom lays nothing out, so the log's rows are given 20 px each.
import { act, fireEvent, render } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import BottomConsole from '../components/layout/BottomConsole';
import { logsAtom } from '../state/logs';
import { runsAtom } from '../state/runs';
import type { LogEntry, RunRecord } from '../types';

vi.mock('../api/client', () => ({ apiGet: vi.fn(() => Promise.resolve({})), apiGetText: vi.fn(() => Promise.resolve('')) }));

const ROW = 20;
const VIEW = 200;
const ROWS = '.console-log-group-header, .console-log-node-header, .console-log-line';

function rect(this: Element): DOMRect {
  const body = this.closest('.console-body');
  if (!body || body === this) return new DOMRect(0, 0, 500, VIEW);
  const rows = Array.from(body.querySelectorAll(ROWS));
  const own = rows.filter(row => this === row || this.contains(row));
  const top = (own.length ? rows.indexOf(own[0]) : 0) * ROW - body.scrollTop;
  return new DOMRect(0, top, 500, own.length * ROW);
}

const line = (run_id: string, index: number): LogEntry => ({
  run_id, node_id: 'aligner', level: 'info', message: `${run_id} line ${index}`, timestamp: `2026-11-24T08:0${run_id.slice(-1)}:01Z`,
});
const lines = (run_id: string, count: number) => Array.from({ length: count }, (_, index) => line(run_id, index));
const run = (run_id: string): RunRecord => ({
  run_id, status: 'running', start_time: `2026-11-24T08:0${run_id.slice(-1)}:00Z`, workflow_name: run_id,
  node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {},
});

function setup(anchorsItself: boolean) {
  vi.stubGlobal('CSS', { escape: (text: string) => text, supports: () => anchorsItself });
  const store = createStore();
  store.set(runsAtom, [run('run-1')]);
  store.set(logsAtom, lines('run-1', 100));
  const { container } = render(<Provider store={store}><BottomConsole onClose={() => undefined} /></Provider>);
  const body = container.querySelector<HTMLElement>('.console-body')!;
  const topOf = (text: string) => Array.from(container.querySelectorAll('.console-log-line'))
    .find(element => element.querySelector('.console-log-msg')?.textContent === text)!.getBoundingClientRect().top;
  const scrollTo = (top: number) => {
    body.scrollTop = top;
    fireEvent.scroll(body);
  };
  const startSecondRun = () => act(() => {
    store.set(runsAtom, [run('run-2'), run('run-1')]);
    store.set(logsAtom, [...store.get(logsAtom), ...lines('run-2', 3)]);
  });
  return { store, body, topOf, scrollTo, startSecondRun };
}

beforeEach(() => {
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(rect);
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(VIEW);
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this.querySelectorAll(ROWS).length * ROW;
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('a scrolled log in an engine without scroll anchoring', () => {
  it('keeps the line being read in place when a newer run appears above it and writes on', () => {
    const { store, body, topOf, scrollTo, startSecondRun } = setup(false);
    scrollTo(610);
    const before = topOf('run-1 line 30');

    startSecondRun();
    // The new group: its header, one node and three lines.
    expect(body.scrollTop).toBe(610 + 5 * ROW);
    expect(topOf('run-1 line 30')).toBe(before);

    act(() => store.set(logsAtom, [...store.get(logsAtom), line('run-2', 3)]));
    expect(topOf('run-1 line 30')).toBe(before);
  });

  it('holds the run around the line once the line itself is gone', () => {
    const { store, body, scrollTo } = setup(false);
    scrollTo(610);
    // The full buffer drops the oldest 40 lines, the one being read among them.
    act(() => store.set(logsAtom, [...lines('run-1', 100).slice(40), ...lines('run-2', 3)]));
    act(() => store.set(runsAtom, [run('run-2'), run('run-1')]));
    expect(body.querySelector('[data-run-id="run-1"]')!.getBoundingClientRect().top).toBe(-610);
  });

  it('does not take the person back when the view was scrolled since', () => {
    const { body, scrollTo, startSecondRun } = setup(false);
    scrollTo(610);
    body.scrollTop = 900;
    startSecondRun();
    expect(body.scrollTop).toBe(900);
  });

  it('holds nothing at the very top, where the new run is what there is to see', () => {
    const { body, scrollTo, startSecondRun } = setup(false);
    scrollTo(0);
    startSecondRun();
    expect(body.scrollTop).toBe(0);
  });
});

it('leaves the view to an engine that anchors by itself', () => {
  const { body, scrollTo, startSecondRun } = setup(true);
  scrollTo(610);
  startSecondRun();
  expect(body.scrollTop).toBe(610);
});

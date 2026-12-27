// A step whose attempt failed and that is tried again: the console says why,
// and the step and the run's message say which attempt it is.
import { act, render, screen } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import NodeRunBadge from '../features/runFeedback/NodeRunBadge';
import { PROGRESS_DELAY_MS, runFeedback } from '../features/runFeedback/runFeedback';
import { toLocalEvents } from '../features/cloudRuns/cloudRunEvents';
import { handleRunEvent } from '../features/runs/bindRunEvents';
import i18n, { setLanguage } from '../i18n';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { canvasRunScopeAtom, getRuns, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const store = getDefaultStore();
const t = i18n.t.bind(i18n) as TFunction;
const workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', edges: [], outputs: {},
  nodes: [{ id: 'filter', type: 'filter_rows', position: [0, 0], params: {} }],
} as unknown as Workflow;
const RETRY = { run_id: 'r1', node_id: 'filter', attempt: 2, max_attempts: 3, error: "Execution failed for filter: Column 'nosuch' not found", delay_seconds: 3 };

const send = (type: string, data: Record<string, unknown>) => act(() => handleRunEvent({ type, data: { run_id: 'r1', ...data } }, { t }));
const lines = () => {
  flushLogs();
  return store.get(logsAtom).map(line => [line.node_id, line.level, line.message]);
};
const step = () => getRuns()[0].node_statuses[0];

beforeEach(async () => {
  await setLanguage('en');
  vi.useFakeTimers();
  runFeedback.reset();
  dismissAllNotifications();
  setLogs([]);
  setRuns([{
    run_id: 'r1', workflow_id: 'wf', workflow_name: 'W', status: 'running', node_statuses: [], node_outputs: {}, execution_plan: ['filter'],
    previews: {}, artifacts: {},
  } as RunRecord]);
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
  send('node_start', { node_id: 'filter', node_type: 'filter_rows', progress: '1/1' });
  setLogs([]);
});
afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  vi.useRealTimers();
});

describe('a step that is tried again', () => {
  const badge = () => render(<ReactFlowProvider><NodeRunBadge nodeId="filter" /></ReactFlowProvider>);

  it('has a line in the console with the attempt, the reason and the wait', () => {
    send('node_retry', RETRY);
    send('node_retry', { ...RETRY, attempt: 3, delay_seconds: 0 });
    expect(lines()).toEqual([
      ['filter', 'warn', "Attempt 1 of 3 failed, trying again in 3 s: Column 'nosuch' not found"],
      ['filter', 'warn', "Attempt 2 of 3 failed, trying again now: Column 'nosuch' not found"],
    ]);
  });

  it('says on the step which attempt it is, until the step ends', () => {
    badge();
    expect(screen.getByRole('img')).toHaveAccessibleName('Running');
    send('node_retry', RETRY);
    expect(screen.getByRole('img')).toHaveAccessibleName(/^Attempt 2 of 3\s+Attempt 1 failed: Column 'nosuch' not found$/);
    expect(screen.getByText('Attempt 2 of 3')).toBeInTheDocument();
    send('node_error', { node_id: 'filter', error: "Column 'nosuch' not found" });
    expect(screen.getByRole('img')).toHaveAccessibleName('Failed');
    expect(step()).not.toHaveProperty('attempt');
  });

  it('starts at its first attempt again in the next pass of a loop', () => {
    send('node_retry', RETRY);
    send('node_start', { node_id: 'filter', scope: 'loop_body', scoped_id: 'loop@0002/filter' });
    expect(step()).not.toHaveProperty('attempt');
  });

  it('is named in the message of the run', () => {
    runFeedback.onSubmitted('r1', 'W');
    send('node_retry', RETRY);
    act(() => { vi.advanceTimersByTime(PROGRESS_DELAY_MS); });
    expect(getNotificationsSnapshot().map(item => item.title)).toEqual([expect.stringMatching(/Attempt 2 of 3$/)]);
  });

  it('keeps an inner step off the canvas and names it in the console', () => {
    send('node_retry', { ...RETRY, scope: 'subgraph', subgraph_path: 'sub', scoped_id: 'sub/filter' });
    expect(step()).not.toHaveProperty('attempt');
    expect(lines().map(line => line[0])).toEqual(['sub/filter']);
  });

  it('is shown for a run in the cloud too', () => {
    const [frame] = toLocalEvents('r1', { seq: 4, type: 'node_retry', payload: RETRY, createdAt: '2026-12-27T10:00:00Z' } as never);
    act(() => handleRunEvent(frame, { t }));
    expect(step().attempt).toMatchObject({ number: 2, of: 3 });
  });

  it('says so without a reason from an engine that sends none', () => {
    send('node_retry', { node_id: 'filter', attempt: 2, max_attempts: 2 });
    expect(lines()).toEqual([['filter', 'warn', 'Attempt 1 of 2 failed, trying again now: Node error']]);
  });
});

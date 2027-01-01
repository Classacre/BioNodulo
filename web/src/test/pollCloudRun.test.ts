import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord } from '../types';
import type { RunSnapshot } from '@bionodulo/contract';
import { createCloudRunPoller } from '../features/runs/pollCloudRun';
import i18n from '../i18n';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';

const { call, getCloudOutputPreview, getCloudRunForPolling } = vi.hoisted(() => ({ call: vi.fn(), getCloudOutputPreview: vi.fn(), getCloudRunForPolling: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  call,
  getCloudOutputPreview,
  getCloudRunForPolling,
  // The event log of a worker older than step events: the run is followed by its log text.
  getRunEventPage: async () => ({ events: [] }),
}));

const initialTime = Date.parse('2026-10-23T05:39:35Z');
function snapshot(patch: Partial<RunSnapshot> = {}): RunSnapshot {
  return { id: 'run-a', workflowId: 'workflow-a', status: 'queued', logs: '',
    workflowContext: { schemaVersion: 1, workflowName: 'Submitted example', executionNodeIds: ['first', 'second'] },
    createdAt: '2026-10-23T04:49:35Z', errorMessage: null, completedAt: null,
    durationMs: null, creditsUsed: null, outputLocation: null, ...patch };
}
function setup(team = 'team-a') {
  const fetchSnapshot = getCloudRunForPolling;
  fetchSnapshot.mockReset();
  fetchSnapshot.mockResolvedValue(snapshot());
  const cloudRunPollGeneration = { current: 0 };
  const cloudRunPollers = { current: new Map<string, () => void>() };
  const record: Partial<RunRecord> = { run_id: 'run-a', status: 'pending' };
  const updateRun = vi.fn((_id: string, patch: Partial<RunRecord>) => Object.assign(record, patch));
  const addLog = vi.fn();
  const t = i18n.getFixedT('en');
  const poll = createCloudRunPoller({ cloudRunPollGeneration, cloudRunPollers,
    setLogs: vi.fn(), updateRun, addLog, t, teamId: team || undefined });
  const stop = () => { for (const cancel of cloudRunPollers.current.values()) cancel(); cloudRunPollers.current.clear(); };
  return { poll, fetchSnapshot, record, updateRun, addLog, cloudRunPollers, cloudRunPollGeneration, stop };
}

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(initialTime); vi.spyOn(document, 'hidden', 'get').mockReturnValue(false); });
afterEach(() => { installMcpRuntime(undefined); vi.clearAllTimers(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe('cloud-run monitoring', () => {
  it('warns immediately for a restored old queued run using server time, without changing its outcome', async () => {
    const s = setup(); s.poll('run-a', { start_time: new Date().toISOString() });
    await vi.advanceTimersByTimeAsync(0);
    expect(s.record).toMatchObject({ status: 'pending', cloud_monitoring_warning: { kind: 'startup-delayed' } });
    expect(s.record.cloud_monitoring_warning?.message).toContain('exceeded 10 minutes');
    expect(s.record.cloud_monitoring_warning?.message).toContain('Last confirmed status: Queued');
    expect(s.record.error).toBeUndefined();
    const announcement = s.record.cloud_monitoring_warning?.message;
    const lastCheck = s.record.cloud_monitoring_warning?.last_successful_check_at;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(s.record.cloud_monitoring_warning?.message).toBe(announcement);
    expect(s.record.cloud_monitoring_warning?.last_successful_check_at).not.toBe(lastCheck);
    expect(s.addLog.mock.calls.filter(([entry]) => entry.level === 'warn')).toHaveLength(1);
    expect(s.addLog.mock.calls.some(([entry]) => /provisioning|Cloud run failed/.test(entry.message))).toBe(false);
    s.stop();
  });

  it('waits until ten minutes and clears the warning only after actual progress or terminal status', async () => {
    const s = setup();
    s.fetchSnapshot.mockResolvedValue(snapshot({ createdAt: new Date(initialTime - 590_000).toISOString() }));
    s.poll('run-a'); await vi.advanceTimersByTimeAsync(0);
    expect(s.record.cloud_monitoring_warning).toBeUndefined();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.record.cloud_monitoring_warning?.kind).toBe('startup-delayed');
    s.fetchSnapshot.mockResolvedValue(snapshot({ status: 'running', logs: '[time] INFO: input started [node:first]' }));
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.record.cloud_monitoring_warning).toBeUndefined();
    expect(s.record.status).toBe('running');
    s.fetchSnapshot.mockResolvedValue(snapshot({ status: 'failed', errorMessage: 'Actual worker failure' }));
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.record).toMatchObject({ status: 'error', error: 'Actual worker failure' });
    expect(s.record.cloud_monitoring_warning).toBeUndefined();
    expect(s.cloudRunPollers.current.size).toBe(0);
  });

  it('shows three consecutive monitoring failures once, retains last check and recovers once', async () => {
    const s = setup(); s.fetchSnapshot.mockResolvedValue(snapshot({ createdAt: new Date().toISOString() }));
    s.poll('run-a'); await vi.advanceTimersByTimeAsync(0);
    s.fetchSnapshot.mockRejectedValue(new Error('transport unavailable'));
    await vi.advanceTimersByTimeAsync(20_000);
    expect(s.record.cloud_monitoring_warning).toBeUndefined();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.record).toMatchObject({ status: 'pending', cloud_monitoring_warning: {
      kind: 'updates-unavailable', last_successful_check_at: new Date(initialTime).toISOString(),
    } });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.addLog.mock.calls.filter(([entry]) => entry.level === 'warn')).toHaveLength(1);
    s.fetchSnapshot.mockResolvedValue(snapshot({ status: 'running', logs: 'Worker callback received' }));
    await vi.advanceTimersByTimeAsync(20_000);
    expect(s.record.cloud_monitoring_warning).toBeUndefined();
    expect(s.record.status).toBe('running');
    expect(s.addLog.mock.calls.filter(([entry]) => entry.message.includes('updates have resumed'))).toHaveLength(1);
    s.stop();
  });

  it('restores a delayed-start warning after transport recovery instead of claiming startup succeeded', async () => {
    const s = setup(); s.fetchSnapshot.mockRejectedValue(new Error('unavailable'));
    s.poll('run-a'); await vi.advanceTimersByTimeAsync(20_000);
    expect(s.record.cloud_monitoring_warning?.kind).toBe('updates-unavailable');
    s.fetchSnapshot.mockResolvedValue(snapshot());
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.record.cloud_monitoring_warning?.kind).toBe('startup-delayed');
    expect(s.record.status).toBe('pending');
    s.stop();
  });

  it.each(['resolve', 'reject'] as const)('ignores a retired owner/unmounted request that later %ss, including ABA', async outcome => {
    const s = setup();
    let complete!: (value: RunSnapshot) => void, reject!: (error: Error) => void;
    s.fetchSnapshot.mockImplementationOnce(() => new Promise((done, fail) => { complete = done; reject = fail; }));
    s.poll('run-a'); await vi.advanceTimersByTimeAsync(0);
    const retiredSignal: AbortSignal = s.fetchSnapshot.mock.calls[0][1];
    s.stop(); s.cloudRunPollGeneration.current += 2;
    expect(retiredSignal.aborted).toBe(true);
    s.fetchSnapshot.mockResolvedValue(snapshot({ status: 'running', logs: 'New owner callback' }));
    s.poll('run-a'); await vi.advanceTimersByTimeAsync(0);
    s.updateRun.mockClear(); s.addLog.mockClear();
    if (outcome === 'resolve') complete(snapshot()); else reject(new Error('retired transport'));
    await vi.advanceTimersByTimeAsync(0);
    expect(s.updateRun).not.toHaveBeenCalled(); expect(s.addLog).not.toHaveBeenCalled();
    expect(s.record.status).toBe('running');
    s.stop();
  });

  // Without it every result of a run stands on its step as "not checked".
  it.each([
    ['a browser', false, 'team-a'], ['a chat, where no bytes travel', true, 'team-a'], ['the desktop app, which names no team', false, ''],
  ])('reads the workflow a finished run executed in %s', async (_where, chat, team) => {
    const key = 'team-a/run-a/ro-crate/workflow/bionodulo-workflow.json';
    const workflow = JSON.stringify({ nodes: [{ id: 'first', type: 'input_file', params: {} }], edges: [] });
    if (chat) installMcpRuntime({} as McpCloudRuntime);
    getCloudOutputPreview.mockReset().mockResolvedValue({ text: async () => workflow });
    call.mockReset().mockImplementation(async (path: string) => (path.endsWith('/outputs')
      ? { outputs: [{ key, name: 'bionodulo-workflow.json', size: workflow.length, url: 'https://outputs.example.test/workflow' }] }
      : { kind: 'text', text: workflow, cut: false, size: workflow.length }));
    const s = setup(team);
    s.fetchSnapshot.mockResolvedValue(snapshot({ status: 'completed', completedAt: '2026-10-23T05:00:00Z' }));
    s.poll('run-a');
    await vi.waitFor(() => expect(s.record.cloud_preview_graph?.nodes).toEqual([{ id: 'first', type: 'input_file' }]));
    expect(getCloudOutputPreview).toHaveBeenCalledTimes(chat ? 0 : 1);
    expect(call.mock.calls.map(([path]) => path).filter(path => path.includes('/outputs/start'))).toEqual(
      chat ? [`/runs/run-a/outputs/start?key=${encodeURIComponent(key)}&bytes=1048576`] : []);
    s.stop();
  });
});

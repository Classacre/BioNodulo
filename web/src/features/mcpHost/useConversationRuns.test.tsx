import { act, renderHook } from '@testing-library/react';
import type { RunSummary } from '@bionodulo/contract';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { installMcpRuntime, type McpCloudRuntime } from '../../mcp/runtime';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import type { Workflow } from '../../types';
import { CONVERSATION_RUNS_POLL_MS, useConversationRuns, type ConversationRunsInput } from './useConversationRuns';

const t = ((key: string, values?: { name?: string }) => (values?.name ? `${key} ${values.name}` : key)) as unknown as TFunction;
const workflow = (id: string, nodes = 1): Workflow => ({
  id, name: id, edges: [], nodes: Array.from({ length: nodes }, (_, index) => ({ id: `n${index}` })),
} as unknown as Workflow);
const run = (id: string, patch: Partial<RunSummary> = {}): RunSummary => ({
  id, workflowId: 'wf', workflowName: 'Counts', status: 'running', createdAt: '2026-12-31T06:49:00Z',
  startedAt: null, completedAt: null, durationMs: null, creditsUsed: null, mine: true, ...patch,
});

/** The hook in a chat, over the runs the website lists for the moment (`listed` when the editor opens). */
function chat(patch: Partial<ConversationRunsInput> = {}, listed: RunSummary[] | null = []) {
  const props: ConversationRunsInput = {
    activeWorkflow: workflow('wf'), cloudRestored: true, teamId: 'team', openCloudWorkflow: vi.fn(async () => true), t,
    cloudRuns: { startedElsewhere: vi.fn(async () => listed), follow: vi.fn() }, ...patch,
  };
  const view = renderHook((input: ConversationRunsInput) => useConversationRuns(input), { initialProps: props });
  return {
    props, view,
    list: (runs: RunSummary[] | null) => { listed = runs; },
    next: () => act(async () => { await vi.advanceTimersByTimeAsync(CONVERSATION_RUNS_POLL_MS); }),
    followed: () => vi.mocked(props.cloudRuns.follow).mock.calls.map(([runs]) => runs.map(item => item.id)),
  };
}
const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const notices = () => getNotificationsSnapshot().map(item => item.title);

let hidden = false;
beforeEach(() => {
  vi.useFakeTimers();
  hidden = false;
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
  installMcpRuntime({} as McpCloudRuntime);
});
afterEach(() => {
  installMcpRuntime(undefined);
  dismissAllNotifications();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('a run the conversation starts', () => {
  it('is followed on the canvas of its workflow, without a notice', async () => {
    const host = chat();
    await settle();
    host.list([run('new')]);
    await host.next();
    await host.next();
    expect(host.followed()).toEqual([['new']]);
    expect(host.props.openCloudWorkflow).not.toHaveBeenCalled();
    expect(notices()).toEqual([]);
  });

  it('is followed also when it had ended before the next reading', async () => {
    const host = chat();
    await settle();
    host.list([run('short', { status: 'failed' })]);
    await host.next();
    expect(host.followed()).toEqual([['short']]);
  });

  it('opens its workflow in a canvas with nothing on it', async () => {
    const host = chat({ activeWorkflow: workflow('untitled', 0) });
    await settle();
    host.list([run('new')]);
    await host.next();
    expect(host.props.openCloudWorkflow).toHaveBeenCalledExactlyOnceWith('wf');
    expect(notices()).toEqual([]);
    expect(host.followed()).toEqual([]);
    host.view.rerender({ ...host.props, activeWorkflow: workflow('wf') });
    expect(host.followed()).toEqual([['new']]);
  });

  it('is told with a way there when another workflow is open', async () => {
    const host = chat({ activeWorkflow: workflow('other') });
    await settle();
    host.list([run('new')]);
    await host.next();
    expect(host.props.openCloudWorkflow).not.toHaveBeenCalled();
    // Several editors of one conversation share an allowance: only the one that shows the run follows it.
    expect(host.followed()).toEqual([]);
    expect(notices()).toEqual(['mcpHost.runStarted Counts']);
    getNotificationsSnapshot()[0].actions[0].onClick('conversation-run');
    expect(host.props.openCloudWorkflow).toHaveBeenCalledExactlyOnceWith('wf');
  });

  it('gives one notice for several runs', async () => {
    const host = chat({ activeWorkflow: workflow('other') });
    await settle();
    host.list([run('two', { workflowName: 'Newest' }), run('one')]);
    await host.next();
    expect(notices()).toEqual(['mcpHost.runStarted Newest']);
    host.view.rerender({ ...host.props, activeWorkflow: workflow('wf') });
    host.view.rerender({ ...host.props, activeWorkflow: workflow('other') });
    host.view.rerender({ ...host.props, activeWorkflow: workflow('wf') });
    expect(host.followed()).toEqual([['two', 'one']]);
  });
});

describe('the runs there were when the editor opened', () => {
  it('are left alone when they have ended', async () => {
    const host = chat({}, [run('earlier', { status: 'completed' })]);
    await settle();
    await host.next();
    expect(host.followed()).toEqual([]);
    expect(notices()).toEqual([]);
  });

  it('are followed while they go on, and move no canvas', async () => {
    const host = chat({ activeWorkflow: workflow('untitled', 0) }, [run('going'), run('earlier', { status: 'completed' })]);
    await settle();
    expect(host.props.openCloudWorkflow).not.toHaveBeenCalled();
    expect(notices()).toEqual(['mcpHost.runStarted Counts']);
    host.view.rerender({ ...host.props, activeWorkflow: workflow('wf') });
    expect(host.followed()).toEqual([['going']]);
  });

  it('are known only from a reading that could tell', async () => {
    const host = chat({}, null);
    await settle();
    host.list([run('earlier', { status: 'completed' })]);
    await host.next();
    expect(host.followed()).toEqual([]);
  });
});

it('leaves a teammate\'s run alone', async () => {
  const host = chat();
  await settle();
  host.list([run('theirs', { mine: false })]);
  await host.next();
  expect(host.followed()).toEqual([]);
});

it('reads nothing while the page is hidden, and at once when it is seen again', async () => {
  const host = chat();
  await settle();
  hidden = true;
  await host.next();
  await host.next();
  expect(host.props.cloudRuns.startedElsewhere).toHaveBeenCalledOnce();
  hidden = false;
  host.list([run('new', { status: 'completed' })]);
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
  await settle();
  expect(host.followed()).toEqual([['new']]);
});

it('goes on after a reading that failed', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  const host = chat();
  await settle();
  vi.mocked(host.props.cloudRuns.startedElsewhere).mockRejectedValueOnce(new Error('offline'));
  await host.next();
  host.list([run('new')]);
  await host.next();
  expect(host.followed()).toEqual([['new']]);
});

it('is idle outside an MCP host, and until the tabs and the team are known', async () => {
  const waiting = chat({ cloudRestored: false });
  const teamless = chat({ teamId: undefined });
  installMcpRuntime(undefined);
  const outside = chat();
  await outside.next();
  for (const host of [waiting, teamless, outside]) expect(host.props.cloudRuns.startedElsewhere).not.toHaveBeenCalled();
});

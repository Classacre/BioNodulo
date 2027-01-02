import { act, renderHook } from '@testing-library/react';
import type { RunSummary } from '@bionodulo/contract';
import type { TFunction } from 'i18next';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import type { Workflow } from '../../types';
import { useConversationRuns, type ConversationRunsInput } from './useConversationRuns';

const t = ((key: string, values?: { name?: string }) => (values?.name ? `${key} ${values.name}` : key)) as unknown as TFunction;
const workflow = (id: string, nodes = 1): Workflow => ({
  id, name: id, edges: [], nodes: Array.from({ length: nodes }, (_, index) => ({ id: `n${index}` })),
} as unknown as Workflow);
const run = (id: string, patch: Partial<RunSummary> = {}): RunSummary => ({
  id, workflowId: 'wf', workflowName: 'Counts', status: 'running', createdAt: '2026-12-31T06:49:00Z',
  startedAt: null, completedAt: null, durationMs: null, creditsUsed: null, mine: true, ...patch,
});

/** The hook after its first reading, over the runs the website lists for the moment (`listed` when the editor opens). */
async function chat(patch: Partial<ConversationRunsInput> = {}, listed: RunSummary[] | null = []) {
  const props: ConversationRunsInput = {
    activeWorkflow: workflow('wf'), teamId: 'team', openCloudWorkflow: vi.fn(async () => true), t,
    cloudRuns: { startedElsewhere: vi.fn(async () => listed), follow: vi.fn() }, ...patch,
  };
  const view = renderHook((input: ConversationRunsInput) => useConversationRuns(input), { initialProps: props });
  const next = async () => {
    let told = false;
    await act(async () => { told = await view.result.current(); });
    return told;
  };
  await next();
  return {
    props, view, next,
    list: (runs: RunSummary[] | null) => { listed = runs; },
    followed: () => vi.mocked(props.cloudRuns.follow).mock.calls.map(([runs]) => runs.map(item => item.id)),
  };
}
const notices = () => getNotificationsSnapshot().map(item => item.title);

afterEach(dismissAllNotifications);

describe('a run the conversation starts', () => {
  it('is followed on the canvas of its workflow, without a notice', async () => {
    const host = await chat();
    host.list([run('new')]);
    await host.next();
    await host.next();
    expect(host.followed()).toEqual([['new']]);
    expect(host.props.openCloudWorkflow).not.toHaveBeenCalled();
    expect(notices()).toEqual([]);
  });

  it('is followed also when it had ended before the next reading', async () => {
    const host = await chat();
    host.list([run('short', { status: 'failed' })]);
    await host.next();
    expect(host.followed()).toEqual([['short']]);
  });

  it('opens its workflow in a canvas with nothing on it', async () => {
    const host = await chat({ activeWorkflow: workflow('untitled', 0) });
    host.list([run('new')]);
    await host.next();
    expect(host.props.openCloudWorkflow).toHaveBeenCalledExactlyOnceWith('wf');
    expect(notices()).toEqual([]);
    expect(host.followed()).toEqual([]);
    host.view.rerender({ ...host.props, activeWorkflow: workflow('wf') });
    expect(host.followed()).toEqual([['new']]);
  });

  it('is told with a way there when another workflow is open', async () => {
    const host = await chat({ activeWorkflow: workflow('other') });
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
    const host = await chat({ activeWorkflow: workflow('other') });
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
    const host = await chat({}, [run('earlier', { status: 'completed' })]);
    await host.next();
    expect(host.followed()).toEqual([]);
    expect(notices()).toEqual([]);
  });

  it('are followed while they go on, and move no canvas', async () => {
    const host = await chat({ activeWorkflow: workflow('untitled', 0) }, [run('going'), run('earlier', { status: 'completed' })]);
    expect(host.props.openCloudWorkflow).not.toHaveBeenCalled();
    expect(notices()).toEqual(['mcpHost.runStarted Counts']);
    host.view.rerender({ ...host.props, activeWorkflow: workflow('wf') });
    expect(host.followed()).toEqual([['going']]);
  });

  it('are known only from a reading that could tell', async () => {
    const host = await chat({}, null);
    host.list([run('earlier', { status: 'completed' })]);
    await host.next();
    expect(host.followed()).toEqual([]);
  });
});

it('leaves a teammate\'s run alone', async () => {
  const host = await chat();
  host.list([run('theirs', { mine: false })]);
  await host.next();
  expect(host.followed()).toEqual([]);
});

it('goes on after a reading that failed', async () => {
  const host = await chat();
  vi.mocked(host.props.cloudRuns.startedElsewhere).mockRejectedValueOnce(new Error('offline'));
  await expect(host.view.result.current()).rejects.toThrow('offline');
  host.list([run('new')]);
  expect(await host.next()).toBe(true);
  expect(host.followed()).toEqual([['new']]);
});

it('says when the runs could not be told, also because the team changed meanwhile', async () => {
  const host = await chat({}, null);
  expect(await host.next()).toBe(false);
  host.list([run('of-the-old-team')]);
  const reading = host.view.result.current();
  host.view.rerender({ ...host.props, teamId: 'other' });
  expect(await reading).toBe(false);
  expect(host.followed()).toEqual([]);
});

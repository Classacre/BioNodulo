import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../../i18n';
import { dismissAllNotifications, dismissNotification, getNotificationsSnapshot } from '../../state/notifications';
import type { CloudSaveStates } from './cloudSaveQueue';
import { useCloudSaveNotices } from './useCloudSaveNotices';

const actions = { retry: vi.fn(), loadLatest: vi.fn(), saveAsCopy: vi.fn() };
const notice = (id: string) => getNotificationsSnapshot().find(notification => notification.id === `cloud-save-${id}`);
const conflict = (key: string): CloudSaveStates => ({ a: { key, phase: 'error', conflict: true } });

function render(states: CloudSaveStates, activeId: string | undefined = 'a') {
  return renderHook(
    (props: { states: CloudSaveStates; activeId: string | undefined }) => useCloudSaveNotices(props.states, props.activeId, actions),
    { initialProps: { states, activeId } },
  );
}

describe('messages about cloud saves that need the user', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    dismissAllNotifications();
  });
  afterEach(() => dismissAllNotifications());

  it('offers both ways out of a conflict', () => {
    render(conflict('k1'));
    expect(notice('a')).toMatchObject({ tone: 'warning', title: 'Someone else changed this workflow', duration: 0 });
    expect(notice('a')!.actions.map(action => action.label)).toEqual(['Load latest', 'Save mine as a copy']);
    expect(String(notice('a')!.message)).toContain('Undo');

    notice('a')!.actions[0].onClick('cloud-save-a');
    expect(actions.loadLatest).toHaveBeenCalledExactlyOnceWith('a');
    notice('a')!.actions[1].onClick('cloud-save-a');
    expect(actions.saveAsCopy).toHaveBeenCalledExactlyOnceWith('a');
  });

  it('brings a closed conflict message back with the next edit of that tab', () => {
    const hook = render(conflict('k1'));
    act(() => dismissNotification('cloud-save-a'));
    expect(notice('a')).toBeUndefined();

    // Nothing changed in the tab: the message stays closed.
    hook.rerender({ states: conflict('k1'), activeId: 'a' });
    expect(notice('a')).toBeUndefined();

    hook.rerender({ states: conflict('k2'), activeId: 'a' });
    expect(notice('a')!.actions.map(action => action.label)).toEqual(['Load latest', 'Save mine as a copy']);

    // And again after being closed again, also when everything was cleared at once.
    act(() => dismissAllNotifications());
    hook.rerender({ states: conflict('k3'), activeId: 'a' });
    expect(notice('a')).toBeDefined();
  });

  it('brings a closed conflict message back when its tab comes on screen again', () => {
    const hook = render(conflict('k1'));
    act(() => dismissNotification('cloud-save-a'));
    hook.rerender({ states: conflict('k1'), activeId: 'b' });
    expect(notice('a')).toBeUndefined();
    hook.rerender({ states: conflict('k1'), activeId: 'a' });
    expect(notice('a')).toBeDefined();
  });

  it('keeps one message per tab in place while it is showing', () => {
    const hook = render(conflict('k1'));
    const first = notice('a')!;
    hook.rerender({ states: conflict('k2'), activeId: 'a' });
    hook.rerender({ states: conflict('k2'), activeId: 'b' });
    expect(getNotificationsSnapshot().filter(notification => notification.id === 'cloud-save-a')).toHaveLength(1);
    expect(notice('a')!.createdAt).toBe(first.createdAt);
  });

  it('removes the message when the tab is saved again or closed', () => {
    const hook = render(conflict('k1'));
    hook.rerender({ states: {}, activeId: 'a' });
    expect(notice('a')).toBeUndefined();
  });

  it('offers a retry for a failed save, once, and turns into the conflict message when the save turns out to be one', () => {
    const hook = render({ a: { key: 'k1', phase: 'error' } });
    expect(notice('a')).toMatchObject({ tone: 'error', title: 'Workflow could not be saved' });
    notice('a')!.actions[0].onClick('cloud-save-a');
    expect(actions.retry).toHaveBeenCalledExactlyOnceWith('a');

    act(() => dismissNotification('cloud-save-a'));
    hook.rerender({ states: { a: { key: 'k1', phase: 'error' } }, activeId: 'a' });
    expect(notice('a')).toBeUndefined();

    hook.rerender({ states: conflict('k1'), activeId: 'a' });
    expect(notice('a')).toMatchObject({ tone: 'warning', title: 'Someone else changed this workflow' });
  });

  it('shows nothing for a save that is waiting or on its way', () => {
    render({ a: { key: 'k1', phase: 'pending' }, b: { key: 'k2', phase: 'saving' }, c: { key: 'k3', phase: 'creating' } });
    expect(getNotificationsSnapshot()).toEqual([]);
  });
});

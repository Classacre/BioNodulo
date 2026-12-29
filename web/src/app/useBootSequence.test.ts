import { renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setCollabHost } from '../api/remoteBase';
import { setToken } from '../auth/authStorage';
import { useBootSequence, type BootSequenceInput } from './useBootSequence';

const mocks = vi.hoisted(() => ({
  bootProgress: vi.fn(), bootDone: vi.fn(), desktop: { value: false }, stopDesktop: vi.fn(), startDesktopSession: vi.fn(),
  refreshHostStatus: vi.fn(async () => undefined), connectEvents: vi.fn(), closeEvents: vi.fn(), queueBootstrap: vi.fn(),
  workflowMessages: vi.fn(),
}));
vi.mock('../state/bootLoader', () => ({ bootProgress: mocks.bootProgress, bootDone: mocks.bootDone }));
vi.mock('../desktop/host', () => ({ isDesktop: () => mocks.desktop.value }));
vi.mock('../desktop/session', () => ({ startDesktopSession: mocks.startDesktopSession }));
vi.mock('../features/issues/issuesStore', () => ({ refreshHostStatus: mocks.refreshHostStatus }));
vi.mock('../api/events', () => ({ connectEvents: mocks.connectEvents, closeEvents: mocks.closeEvents }));
vi.mock('../hooks/workflow/useWorkflowMessages', () => ({ useWorkflowMessages: mocks.workflowMessages }));
vi.mock('../features/runs/useRunQueueBootstrap', () => ({ useRunQueueBootstrap: mocks.queueBootstrap }));

const t = ((key: string) => key) as unknown as TFunction;
const input = (patch: Partial<BootSequenceInput> = {}): BootSequenceInput => ({
  settingsReady: false, catalogueLoaded: false, configResolved: false, editorMode: false, cloudRestored: false,
  hostFeaturesEnabled: false, authUserId: undefined, t, ...patch,
});
beforeEach(() => {
  for (const mock of Object.values(mocks)) if (typeof mock === 'function') mock.mockClear();
  mocks.startDesktopSession.mockImplementation(() => mocks.stopDesktop);
});
afterEach(() => {
  mocks.desktop.value = false;
  setCollabHost(null);
  localStorage.clear();
});

describe('the start of the editor', () => {
  it('moves the boot screen along and takes it away once, when settings and catalogue have settled', () => {
    const { rerender } = renderHook((props: BootSequenceInput) => useBootSequence(props), { initialProps: input() });
    expect(mocks.bootProgress).toHaveBeenLastCalledWith(55, 'boot.loadingSettings');
    rerender(input({ settingsReady: true }));
    expect(mocks.bootProgress).toHaveBeenLastCalledWith(70, 'boot.loadingSettings');
    expect(mocks.bootDone).not.toHaveBeenCalled();
    rerender(input({ settingsReady: true, catalogueLoaded: true }));
    expect(mocks.bootProgress).toHaveBeenCalledWith(90, 'boot.loadingNodes');
    expect(mocks.bootProgress).toHaveBeenLastCalledWith(100, 'boot.ready');
    rerender(input({ settingsReady: true, catalogueLoaded: true, authUserId: 'someone' }));
    expect(mocks.bootDone).toHaveBeenCalledOnce();
  });

  it('starts the desktop app\'s part once in the desktop app, and stops it when it goes', async () => {
    mocks.desktop.value = true;
    const { rerender, unmount } = renderHook((props: BootSequenceInput) => useBootSequence(props), { initialProps: input() });
    await vi.waitFor(() => expect(mocks.startDesktopSession).toHaveBeenCalledOnce());
    expect(mocks.startDesktopSession).toHaveBeenCalledWith(t);
    rerender(input({ settingsReady: true, authUserId: 'someone' }));
    expect(mocks.startDesktopSession).toHaveBeenCalledOnce();
    unmount();
    expect(mocks.stopDesktop).toHaveBeenCalledOnce();
  });

  it('does not start the desktop\'s part when it goes before that part has loaded', async () => {
    mocks.desktop.value = true;
    const { unmount } = renderHook(() => useBootSequence(input()));
    unmount();
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(mocks.startDesktopSession).not.toHaveBeenCalled();
  });

  it('knows the open tabs once the configuration is in and, hosted, the cloud tabs are restored', () => {
    const { result, rerender } = renderHook((props: BootSequenceInput) => useBootSequence(props), { initialProps: input() });
    expect(result.current.openTabsKnown).toBe(false);
    rerender(input({ configResolved: true }));
    expect(result.current.openTabsKnown).toBe(true);
    rerender(input({ configResolved: true, editorMode: true }));
    expect(result.current.openTabsKnown).toBe(false);
    rerender(input({ configResolved: true, editorMode: true, cloudRestored: true }));
    expect(result.current.openTabsKnown).toBe(true);
  });

  it('loads nothing of the desktop outside the desktop app', async () => {
    renderHook(() => useBootSequence(input()));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(mocks.startDesktopSession).not.toHaveBeenCalled();
  });

  it('reads the host and connects to its run events only on a host of its own, again after a sign-in', () => {
    const { rerender } = renderHook((props: BootSequenceInput) => useBootSequence(props), { initialProps: input() });
    expect(mocks.refreshHostStatus).not.toHaveBeenCalled();
    expect(mocks.connectEvents).not.toHaveBeenCalled();
    expect(mocks.queueBootstrap).toHaveBeenLastCalledWith(false);
    expect(mocks.workflowMessages).toHaveBeenCalled();

    rerender(input({ hostFeaturesEnabled: true }));
    expect(mocks.refreshHostStatus).toHaveBeenCalledOnce();
    expect(mocks.connectEvents).toHaveBeenCalledOnce();
    expect(mocks.queueBootstrap).toHaveBeenLastCalledWith(true);

    rerender(input({ hostFeaturesEnabled: true, authUserId: 'someone' }));
    expect(mocks.closeEvents).toHaveBeenCalledOnce();
    expect(mocks.connectEvents).toHaveBeenCalledTimes(2);
    expect(mocks.refreshHostStatus).toHaveBeenCalledOnce();
  });

  it('connects to its own host with the token for that one, also while a room on another machine is open', () => {
    setToken('own');
    renderHook(() => useBootSequence(input({ hostFeaturesEnabled: true })));
    setCollabHost({ base: 'https://x.trycloudflare.com', guest: { token: 'guest', user: { id: 'g', name: 'Grace', color: '#123456' } } }, 'room-1');
    const url = new URL((mocks.connectEvents.mock.calls[0][0] as () => string)());
    expect([url.host, url.searchParams.get('token')]).toEqual([window.location.host, 'own']);
  });
});

import { renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useBootSequence, type BootSequenceInput } from './useBootSequence';

const mocks = vi.hoisted(() => ({
  bootProgress: vi.fn(), bootDone: vi.fn(), offerUpdateOnStartup: vi.fn(async () => ({ available: false })),
  refreshHostStatus: vi.fn(async () => undefined), connectEvents: vi.fn(), closeEvents: vi.fn(), queueBootstrap: vi.fn(),
  workflowMessages: vi.fn(),
}));
vi.mock('../state/bootLoader', () => ({ bootProgress: mocks.bootProgress, bootDone: mocks.bootDone }));
vi.mock('../utils/appUpdate', () => ({ offerUpdateOnStartup: mocks.offerUpdateOnStartup }));
vi.mock('../features/issues/issuesStore', () => ({ refreshHostStatus: mocks.refreshHostStatus }));
vi.mock('../api/events', () => ({ connectEvents: mocks.connectEvents, closeEvents: mocks.closeEvents }));
vi.mock('../hooks/workflow/useWorkflowMessages', () => ({ useWorkflowMessages: mocks.workflowMessages }));
vi.mock('../features/runs/useRunQueueBootstrap', () => ({ useRunQueueBootstrap: mocks.queueBootstrap }));

const t = ((key: string) => key) as unknown as TFunction;
const input = (patch: Partial<BootSequenceInput> = {}): BootSequenceInput => ({
  settingsReady: false, catalogueLoaded: false, configResolved: false, editorMode: false, cloudRestored: false,
  hostFeaturesEnabled: false, authUserId: undefined, t, ...patch,
});
type Shell = { event?: { listen?: (event: string, handler: (event: { payload: { available: boolean; version?: string } }) => void) => Promise<() => void> } };
const setShell = (shell: Shell | undefined) => { (window as unknown as { __TAURI__?: Shell }).__TAURI__ = shell; };

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockClear();
});
afterEach(() => setShell(undefined));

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

  it('offers a new desktop version when the shell says there is one, and stops listening when it goes', async () => {
    let handler: ((event: { payload: { available: boolean; version?: string } }) => void) | undefined;
    const stop = vi.fn();
    setShell({ event: { listen: vi.fn(async (event, listener) => {
      if (event !== 'app:update-available') return () => undefined;
      handler = listener;
      return stop;
    }) } });
    const { unmount } = renderHook(() => useBootSequence(input()));
    await vi.waitFor(() => expect(handler).toBeDefined());

    handler!({ payload: { available: false } });
    expect(mocks.offerUpdateOnStartup).not.toHaveBeenCalled();
    handler!({ payload: { available: true, version: '0.2.0' } });
    expect(mocks.offerUpdateOnStartup).toHaveBeenCalledOnce();
    unmount();
    expect(stop).toHaveBeenCalledOnce();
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

  it('asks nothing about updates outside the desktop shell', () => {
    renderHook(() => useBootSequence(input()));
    expect(mocks.offerUpdateOnStartup).not.toHaveBeenCalled();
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
});

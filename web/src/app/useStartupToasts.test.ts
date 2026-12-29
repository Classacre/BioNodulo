import { renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { useStartupToasts, type StartupToastsInput } from './useStartupToasts';

const t = ((key: string) => key) as unknown as TFunction;
const input = (patch: Partial<StartupToastsInput> = {}): StartupToastsInput => ({
  registryRestoreFailures: {}, retryRegistryRestore: vi.fn(), catalogueError: null, refreshCatalogue: vi.fn(),
  cloudLoadFailure: 0, newCloudWorkflow: vi.fn(), t, ...patch,
});
const shown = () => getNotificationsSnapshot().map(item => [item.id, item.title]);

beforeEach(() => dismissAllNotifications());

describe('what the editor could not load at start', () => {
  it('is said while it lasts, once, with the way out', () => {
    const { rerender } = renderHook((props: StartupToastsInput) => useStartupToasts(props), { initialProps: input() });
    expect(shown()).toEqual([]);

    const props = input({
      registryRestoreFailures: { a: 'x' }, catalogueError: new ApiError('no session', 401, 'Unauthorized', null), cloudLoadFailure: 1,
    });
    rerender(props);
    expect(shown()).toEqual(expect.arrayContaining([
      ['registry-node-restore-error', 'registry.restoreErrorTitle'],
      ['object-info-error', 'objectInfo.authErrorTitle'],
      ['cloud-workflow-load-error', 'cloudSave.loadFailedTitle'],
    ]));
    getNotificationsSnapshot().find(item => item.id === 'object-info-error')!.actions![0].onClick();
    expect(props.refreshCatalogue).toHaveBeenCalledOnce();

    rerender(input());
    expect(shown()).toEqual([]);
  });

  it('names a failed catalogue load that is not about the session as a load error', () => {
    renderHook(() => useStartupToasts(input({ catalogueError: new Error('offline') })));
    expect(shown()).toEqual([['object-info-error', 'objectInfo.loadErrorTitle']]);
  });

  it('says another failure to load the cloud workflows again after the first was dismissed', () => {
    const newCloudWorkflow = vi.fn();
    const { rerender } = renderHook((props: StartupToastsInput) => useStartupToasts(props), {
      initialProps: input({ cloudLoadFailure: 1, newCloudWorkflow }),
    });
    expect(shown()).toEqual([['cloud-workflow-load-error', 'cloudSave.loadFailedTitle']]);
    dismissAllNotifications();

    // The same failure, rendered again, is not said twice.
    rerender(input({ cloudLoadFailure: 1, newCloudWorkflow }));
    expect(shown()).toEqual([]);

    rerender(input({ cloudLoadFailure: 2, newCloudWorkflow }));
    expect(shown()).toEqual([['cloud-workflow-load-error', 'cloudSave.loadFailedTitle']]);
  });
});

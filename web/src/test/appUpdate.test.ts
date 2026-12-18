import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { UpdateProgress } from '../desktop/host';

const notify = vi.fn();
vi.mock('../state/notifications', () => ({ notify: (o: unknown) => notify(o) }));

const shell = vi.hoisted(() => ({
  checkForUpdate: vi.fn<() => Promise<unknown>>(),
  requestUpdateInstall: vi.fn<() => Promise<boolean>>(),
  progress: null as ((progress: UpdateProgress) => void) | null,
}));
vi.mock('../desktop/host', () => ({
  checkForUpdate: shell.checkForUpdate,
  requestUpdateInstall: shell.requestUpdateInstall,
  onUpdateProgress: (handler: (progress: UpdateProgress) => void) => {
    shell.progress = handler;
    return () => { shell.progress = null; };
  },
}));

import i18n from '../i18n';
import { offerUpdateOnStartup } from '../utils/appUpdate';

// The real English catalogue, so the assertions test the message the user sees.
const t = i18n.getFixedT('en');

type Toast = { id?: string; title: string; message?: string; tone?: string; duration?: number; progress?: number | null; actions?: { label: string; onClick: () => void }[] };
const lastToast = () => notify.mock.calls.at(-1)![0] as Toast;

beforeEach(() => {
  notify.mockClear();
  shell.checkForUpdate.mockReset();
  shell.requestUpdateInstall.mockReset();
  shell.progress = null;
});

describe('startup update offer', () => {
  it('offers an update when one is published', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: true, version: '0.1.0-alpha.7', currentVersion: '0.1.0-alpha.6' });

    await offerUpdateOnStartup(t);

    expect(notify).toHaveBeenCalledOnce();
    const options = lastToast();
    expect(options.title).toContain('0.1.0-alpha.7');
    // A toast about restarting must not expire before it is read.
    expect(options.duration).toBe(0);
  });

  it('warns that installing restarts the app', async () => {
    // A running workflow would be lost, so the user has to be told before
    // clicking, not after.
    shell.checkForUpdate.mockResolvedValue({ available: true, version: '9.9.9', currentVersion: '1.0.0' });

    await offerUpdateOnStartup(t);

    expect(lastToast().message).toMatch(/restart/i);
  });

  it('asks the shell to install only when the user asks, and keeps the offer after "Not now"', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: true, version: '9.9.9', currentVersion: '1.0.0' });
    shell.requestUpdateInstall.mockResolvedValue(false);

    await offerUpdateOnStartup(t);
    expect(shell.requestUpdateInstall).not.toHaveBeenCalled();

    lastToast().actions![0].onClick();
    await vi.waitFor(() => expect(shell.requestUpdateInstall).toHaveBeenCalledOnce());
    await vi.waitFor(() => expect(shell.progress).toBeNull());
    expect(notify).toHaveBeenCalledOnce();
  });

  it('shows the download in the offer while the shell downloads', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: true, version: '9.9.9', currentVersion: '1.0.0' });
    // The app restarts once the update is installed: the request never resolves.
    shell.requestUpdateInstall.mockReturnValue(new Promise(() => undefined));

    await offerUpdateOnStartup(t);
    lastToast().actions![0].onClick();
    await vi.waitFor(() => expect(shell.progress).not.toBeNull());

    shell.progress!({ downloaded: 25, total: 100, finished: false });
    expect(lastToast()).toMatchObject({ id: 'app-update-available', tone: 'loading', progress: 25, actions: [] });
    expect(lastToast().title).toContain('9.9.9');
    shell.progress!({ downloaded: 3, total: null, finished: false });
    expect(lastToast().progress).toBeNull();
  });

  it('turns the offer into the failure, with the shell\'s reason and another try', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: true, version: '9.9.9', currentVersion: '1.0.0' });
    shell.requestUpdateInstall.mockRejectedValue(new Error('Could not download the update: timed out'));

    await offerUpdateOnStartup(t);
    lastToast().actions![0].onClick();
    await vi.waitFor(() => expect(lastToast().tone).toBe('error'));

    expect(lastToast()).toMatchObject({ id: 'app-update-available', title: 'Update failed', message: 'Could not download the update: timed out' });
    expect(shell.progress).toBeNull();
    shell.requestUpdateInstall.mockResolvedValue(false);
    lastToast().actions![0].onClick();
    await vi.waitFor(() => expect(shell.requestUpdateInstall).toHaveBeenCalledTimes(2));
  });

  it('says nothing when the app is current', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: false, currentVersion: '1.0.0' });

    await offerUpdateOnStartup(t);

    expect(notify).not.toHaveBeenCalled();
  });

  it('stays silent when the shell cannot be asked', async () => {
    // The browser, or an address the shell refuses: nothing to offer, nothing to report.
    shell.checkForUpdate.mockRejectedValue(new Error('unavailable'));

    await expect(offerUpdateOnStartup(t)).resolves.toBeNull();
    expect(notify).not.toHaveBeenCalled();
  });

  it('ignores an available update with no version', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: true, currentVersion: '1.0.0' });

    await offerUpdateOnStartup(t);

    expect(notify).not.toHaveBeenCalled();
  });
});

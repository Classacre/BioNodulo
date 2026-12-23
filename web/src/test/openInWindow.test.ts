import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { openInWindow } from '../components/layout/console/openInWindow';

const shell = vi.hoisted(() => ({ isDesktop: vi.fn(), openInWindow: vi.fn() }));
vi.mock('../desktop/host', () => shell);

const URL_OF_REPORT = '/api/previews/r/n?path=report.html';

describe('openInWindow', () => {
  const open = vi.fn();

  beforeEach(() => {
    open.mockReset();
    shell.isDesktop.mockReset().mockReturnValue(false);
    shell.openInWindow.mockReset();
    vi.stubGlobal('open', open);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('opens a browser tab that has no way back to the editor', () => {
    openInWindow(URL_OF_REPORT, 'report.html');

    expect(open.mock.calls).toEqual([[URL_OF_REPORT, '_blank', 'noopener']]);
  });

  it('asks the desktop shell for a window and opens no tab', async () => {
    shell.isDesktop.mockReturnValue(true);
    shell.openInWindow.mockResolvedValue(undefined);

    openInWindow(URL_OF_REPORT, 'report.html');
    await Promise.resolve();

    expect(shell.openInWindow.mock.calls).toEqual([[URL_OF_REPORT, 'report.html']]);
    expect(open).not.toHaveBeenCalled();
  });

  it('falls back to a tab without a way back when the desktop shell refuses', async () => {
    shell.isDesktop.mockReturnValue(true);
    shell.openInWindow.mockRejectedValue(new Error('refused'));

    openInWindow(URL_OF_REPORT, 'report.html');

    await vi.waitFor(() => expect(open.mock.calls).toEqual([[URL_OF_REPORT, '_blank', 'noopener']]));
  });
});

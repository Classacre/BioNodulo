// What the editor does with the desktop shell, through desktop/host.ts: the
// update offer, bionodulo:// links, links to other sites, the Local execution
// entry, Show in folder and the temporary-address note. host.test.ts checks
// that each host function reaches the shell; here the host is a stand-in.
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DesktopInfo, HostCommand, LocalExecutionStatus } from '../desktop/host';
import type { Workflow } from '../types';

const shell = vi.hoisted(() => ({
  desktop: false,
  info: null as unknown,
  status: null as unknown,
  deliver: null as ((link: string) => void) | null,
  getDesktopInfo: vi.fn(),
  getLocalExecutionStatus: vi.fn(),
  checkForUpdate: vi.fn(),
  requestUpdateInstall: vi.fn(),
  openExternal: vi.fn(),
  openInWindow: vi.fn(),
  openLocalExecutionSetup: vi.fn(),
  revealPath: vi.fn(),
}));
vi.mock('../desktop/host', async importOriginal => {
  const real = await importOriginal<typeof import('../desktop/host')>();
  const answer = <T,>(command: HostCommand, value: () => T) =>
    shell.desktop ? Promise.resolve().then(value) : Promise.reject(new real.DesktopUnavailable(command));
  return {
    ...real,
    isDesktop: () => shell.desktop,
    getDesktopInfo: shell.getDesktopInfo.mockImplementation(() => answer('get_desktop_info', () => shell.info)),
    getLocalExecutionStatus: shell.getLocalExecutionStatus.mockImplementation(() =>
      answer('get_local_execution_status', () => {
        if (shell.status instanceof Error) throw shell.status;
        return shell.status;
      })),
    checkForUpdate: shell.checkForUpdate,
    requestUpdateInstall: shell.requestUpdateInstall,
    openExternal: shell.openExternal,
    openInWindow: shell.openInWindow,
    openLocalExecutionSetup: shell.openLocalExecutionSetup,
    revealPath: shell.revealPath,
    onDeepLink: (handler: (link: string) => void) => {
      if (!shell.desktop) return () => undefined;
      shell.deliver = handler;
      return () => { shell.deliver = null; };
    },
  };
});

const collab = vi.hoisted(() => ({ requestCollab: vi.fn() }));
vi.mock('../state/collabSession', async importOriginal => ({
  ...(await importOriginal<typeof import('../state/collabSession')>()),
  requestCollab: collab.requestCollab,
}));
vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: vi.fn(() => Promise.reject(new Error('no backend'))),
}));

import i18n from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { startDesktopSession } from '../desktop/session';
import SettingsPanel from '../components/panels/SettingsPanel';
import ConsoleHeader from '../components/layout/console/ConsoleHeader';
import DynamicIsland from '../components/layout/status-island/DynamicIsland';
import { openInWindow } from '../components/layout/console/openInWindow';
import { openExternal } from '../utils/links';

const t = i18n.getFixedT('en');

const WINDOWS_NOT_SET_UP: LocalExecutionStatus = {
  supported: true, requiresWsl: true, enabled: false, state: 'distro-missing', message: 'x', userFixable: true, registered: false,
};
const LINUX: LocalExecutionStatus = {
  supported: true, requiresWsl: false, enabled: false, state: 'ready', message: 'x', userFixable: true, registered: false,
};
const info = (address: DesktopInfo['address']): DesktopInfo => ({
  version: '0.2.0', backendUrl: 'http://127.0.0.1:8188', platform: 'windows', localExecution: true, address,
});

const workflow: Workflow = {
  version: '1.0', app: 'BioNodulo', name: 'w', description: '',
  nodes: [{ id: 'n1', type: 'input_file', position: [0, 0], params: {}, node_info: { id: 'input_file', display_name: 'Input', category: 'Input' } } as Workflow['nodes'][number]],
  edges: [], groups: [],
};

let stopSession: (() => void) | null = null;

beforeEach(() => {
  shell.desktop = false;
  shell.info = info(null);
  shell.status = WINDOWS_NOT_SET_UP;
  shell.deliver = null;
  for (const fn of [shell.checkForUpdate, shell.requestUpdateInstall, shell.openExternal, shell.openInWindow, shell.openLocalExecutionSetup, shell.revealPath, collab.requestCollab]) fn.mockReset();
  shell.getDesktopInfo.mockClear();
  shell.getLocalExecutionStatus.mockClear();
  shell.checkForUpdate.mockResolvedValue({ available: false, currentVersion: '0.2.0' });
  shell.openExternal.mockResolvedValue(true);
});

afterEach(() => {
  stopSession?.();
  stopSession = null;
  dismissAllNotifications();
  vi.restoreAllMocks();
});

const desktopSession = () => {
  shell.desktop = true;
  stopSession = startDesktopSession(t);
};

describe('the update offer', () => {
  it('appears when the shell has a newer version, and installing asks the shell', async () => {
    shell.checkForUpdate.mockResolvedValue({ available: true, version: '0.3.0', currentVersion: '0.2.0' });
    shell.requestUpdateInstall.mockResolvedValue(false);
    desktopSession();

    await waitFor(() => expect(getNotificationsSnapshot()[0]?.title).toBe('BioNodulo 0.3.0 is available'));
    const offer = getNotificationsSnapshot()[0];
    expect(offer.actions.map(action => action.label)).toEqual(['Install and restart']);
    act(() => offer.actions[0].onClick(offer.id));
    await waitFor(() => expect(shell.requestUpdateInstall).toHaveBeenCalledOnce());
  });
});

describe('a bionodulo://open link', () => {
  it('joins the room it names', () => {
    desktopSession();
    expect(shell.deliver).not.toBeNull();
    shell.deliver!('bionodulo://open?h=https%3A%2F%2Fx.trycloudflare.com&w=room-1&i=tok');
    expect(collab.requestCollab).toHaveBeenCalledWith({
      type: 'join', target: { workflowId: 'room-1', inviteToken: 'tok', host: { base: 'https://x.trycloudflare.com', guest: null } },
    });
  });

  it('is no longer followed once the session stops', () => {
    desktopSession();
    stopSession!();
    stopSession = null;
    expect(shell.deliver).toBeNull();
  });
});

describe('links to other sites in the desktop app', () => {
  /** Whether the editor took the click; jsdom is then kept from following the link. */
  const click = (anchor: HTMLAnchorElement): boolean => {
    let taken = false;
    const last = (event: Event) => {
      taken = event.defaultPrevented;
      event.preventDefault();
    };
    window.addEventListener('click', last);
    document.body.appendChild(anchor);
    anchor.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 }));
    anchor.remove();
    window.removeEventListener('click', last);
    return taken;
  };
  const link = (href: string) => Object.assign(document.createElement('a'), { href });

  it('open in the system browser through the shell', async () => {
    desktopSession();
    expect(click(link('https://docs.bionodulo.com/x'))).toBe(true);
    await waitFor(() => expect(shell.openExternal).toHaveBeenCalledWith('https://docs.bionodulo.com/x'));
    click(link('mailto:help@bionodulo.com'));
    await waitFor(() => expect(shell.openExternal).toHaveBeenCalledWith('mailto:help@bionodulo.com'));
  });

  it('leave the editor\'s own pages, downloads and clicks a handler took alone', () => {
    desktopSession();
    expect(click(link(`${window.location.origin}/api/previews/a.png`))).toBe(false);
    const download = link('https://example.org/file.csv');
    download.setAttribute('download', '');
    expect(click(download)).toBe(false);
    const taken = link('https://example.org/');
    taken.addEventListener('click', event => event.preventDefault());
    click(taken);
    expect(shell.openExternal).not.toHaveBeenCalled();
  });

  it('fall back to a new window when the shell does not answer this page', async () => {
    shell.desktop = true;
    shell.openExternal.mockRejectedValue(new Error('unavailable'));
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    openExternal('https://bionodulo.com/changelog');
    await waitFor(() => expect(open).toHaveBeenCalledWith('https://bionodulo.com/changelog', '_blank', 'noopener,noreferrer'));
  });

  it('open in a new tab in the browser, without the shell', () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    openExternal('https://bionodulo.com/changelog');
    expect(open).toHaveBeenCalledOnce();
    expect(shell.openExternal).not.toHaveBeenCalled();
  });
});

describe('Open in window', () => {
  it('asks the shell, and opens a tab when the shell refuses', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    shell.desktop = true;
    shell.openInWindow.mockRejectedValue(new Error('Only a page of BioNodulo itself can be shown in a window.'));
    openInWindow('/api/previews/a.png', 'a.png');
    expect(shell.openInWindow).toHaveBeenCalledWith('/api/previews/a.png', 'a.png');
    await waitFor(() => expect(open).toHaveBeenCalledWith('/api/previews/a.png', '_blank', 'noopener'));
  });
});

describe('the Local execution entry in Settings', () => {
  const openExecution = () => {
    render(<SettingsPanel onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Execution' }));
  };

  it('is not there outside the desktop app, and the shell is not asked', () => {
    openExecution();
    expect(screen.queryByText('Local execution')).toBeNull();
    expect(shell.getLocalExecutionStatus).not.toHaveBeenCalled();
  });

  it('shows where setup stands on Windows and opens the setup page', async () => {
    shell.desktop = true;
    shell.openLocalExecutionSetup.mockResolvedValue(false);
    openExecution();
    expect(screen.getByText('Local execution')).toBeInTheDocument();
    expect(await screen.findByText('Not set up')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Open setup…' }));
    expect(shell.openLocalExecutionSetup).toHaveBeenCalledOnce();
  });

  it('says that WSL does not answer, and still opens the setup page', async () => {
    shell.desktop = true;
    shell.status = { ...WINDOWS_NOT_SET_UP, enabled: true, state: 'wsl-not-answering', userFixable: false };
    openExecution();
    expect(await screen.findByText('WSL not answering')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open setup…' })).toBeInTheDocument();
  });

  it('says why when the setup page cannot open', async () => {
    shell.desktop = true;
    shell.openLocalExecutionSetup.mockRejectedValue(new Error('This is already under way.'));
    openExecution();
    fireEvent.click(await screen.findByRole('button', { name: 'Open setup…' }));
    await waitFor(() => expect(getNotificationsSnapshot()[0]).toMatchObject({
      title: 'Could not open local execution setup', message: 'This is already under way.', tone: 'error',
    }));
  });

  it('offers no setup where workflows run natively', async () => {
    shell.desktop = true;
    shell.status = LINUX;
    openExecution();
    expect(await screen.findByText('Workflows run directly on this computer.')).toBeInTheDocument();
    expect(screen.getByText('On')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open setup…' })).toBeNull();
  });

  it('offers nothing to press when the shell does not answer this window', async () => {
    shell.desktop = true;
    shell.status = new Error('unavailable');
    openExecution();
    expect(await screen.findByText(/does not answer this window/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open setup…' })).toBeNull();
  });
});

describe('Show in folder', () => {
  const header = () => render(
    <ConsoleHeader tab="logs" onTab={() => undefined} editorMode={false} logCount={0} outputCount={0}
      outputFolder="/workspace/runs/r1" onClose={() => undefined} t={t} />,
  );

  it('is not offered in the browser', () => {
    header();
    expect(screen.getByRole('button', { name: 'Copy output folder path' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Show the output folder in the file manager' })).toBeNull();
  });

  it('asks the shell to select the run\'s folder, and says why it could not', async () => {
    shell.desktop = true;
    shell.revealPath.mockRejectedValue(new Error('That location is outside the workspace.'));
    header();
    fireEvent.click(screen.getByRole('button', { name: 'Show the output folder in the file manager' }));
    expect(shell.revealPath).toHaveBeenCalledWith('/workspace/runs/r1');
    await waitFor(() => expect(getNotificationsSnapshot()[0]).toMatchObject({
      title: 'Could not show the folder', message: 'That location is outside the workspace.',
    }));
  });
});

describe('the temporary-address note', () => {
  it('is in the status island while the editor runs away from its usual port', async () => {
    shell.desktop = true;
    shell.info = info({ port: 49152, home_port: 8188 });
    render(<DynamicIsland workflow={{ ...workflow, nodes: [] }} systemStats={false} />);
    const note = await screen.findByText('Temporary address');
    expect(note.getAttribute('title')).toContain('Port 8188 was taken, so this window runs on port 49152.');
  });

  it('is not there on the usual port, nor in the browser', async () => {
    shell.desktop = true;
    shell.info = info({ port: 8188, home_port: 8188 });
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    await waitFor(() => expect(shell.getDesktopInfo).toHaveBeenCalledOnce());
    await Promise.resolve();
    expect(screen.queryByText('Temporary address')).toBeNull();

    shell.desktop = false;
    shell.getDesktopInfo.mockClear();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    expect(shell.getDesktopInfo).not.toHaveBeenCalled();
  });
});

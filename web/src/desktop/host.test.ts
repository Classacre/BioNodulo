import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  checkForUpdate,
  DesktopUnavailable,
  getDesktopInfo,
  getLocalExecutionStatus,
  HOST_COMMANDS,
  isDesktop,
  onDeepLink,
  onUpdateProgress,
  openExternal,
  openInWindow,
  openLocalExecutionSetup,
  requestUpdateInstall,
  revealPath,
  takePendingDeepLink,
  type HostCommand,
} from './host';

type Invoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>;

/**
 * Installs a stand-in for the shell's global. It records every property the
 * code reads off it, so a test can tell that nothing but core.invoke is used:
 * the shell grants the editor no event permission, so a listen would be
 * refused.
 */
function fakeShell(invoke: Invoke): { reads: string[] } {
  const reads: string[] = [];
  const core = new Proxy({ invoke }, {
    get(target, key) {
      reads.push(`core.${String(key)}`);
      return Reflect.get(target, key);
    },
  });
  const root = new Proxy({ core }, {
    get(target, key) {
      reads.push(String(key));
      return Reflect.get(target, key);
    },
  });
  (window as unknown as { __TAURI__?: unknown }).__TAURI__ = root;
  return { reads };
}

afterEach(() => {
  delete (window as unknown as { __TAURI__?: unknown }).__TAURI__;
});

const CALLS: Record<HostCommand, { run: () => Promise<unknown>; args?: Record<string, unknown> }> = {
  get_desktop_info: { run: getDesktopInfo },
  check_for_update: { run: checkForUpdate },
  request_update_install: { run: requestUpdateInstall },
  get_local_execution_status: { run: getLocalExecutionStatus },
  take_pending_deep_link: { run: takePendingDeepLink },
  open_external: { run: () => openExternal('https://bionodulo.com'), args: { url: 'https://bionodulo.com' } },
  open_in_window: { run: () => openInWindow('/api/previews/a.png', 'a.png'), args: { url: '/api/previews/a.png', title: 'a.png' } },
  open_local_execution_setup: { run: openLocalExecutionSetup },
  reveal_path: { run: () => revealPath('/workspace/runs/1'), args: { path: '/workspace/runs/1' } },
};

describe('the commands the editor may call', () => {
  it('are exactly the ones the shell grants the editor in spa.json', () => {
    const capability = JSON.parse(
      readFileSync(resolve(process.cwd(), '../desktop/src-tauri/capabilities/spa.json'), 'utf-8'),
    ) as { permissions: string[] };
    const granted = capability.permissions.map(permission => permission.replace(/^allow-/, '').replace(/-/g, '_'));
    expect([...HOST_COMMANDS].sort()).toEqual([...granted].sort());
    // No event or plugin permission: the editor cannot listen to the shell.
    expect(capability.permissions.every(permission => permission.startsWith('allow-'))).toBe(true);
  });

  it.each(HOST_COMMANDS)('%s goes to the shell under its own name, with its arguments', async command => {
    const invoke = vi.fn(async () => 'answer');
    fakeShell(invoke);
    await expect(CALLS[command].run()).resolves.toBe('answer');
    expect(invoke).toHaveBeenCalledOnce();
    expect(invoke).toHaveBeenCalledWith(command, CALLS[command].args);
  });
});

describe('outside the shell', () => {
  it('is not the desktop, and every command reports that it is unavailable', async () => {
    expect(isDesktop()).toBe(false);
    for (const command of HOST_COMMANDS) {
      const failure = await CALLS[command].run().catch((error: unknown) => error);
      expect(failure, command).toBeInstanceOf(DesktopUnavailable);
      expect((failure as DesktopUnavailable).command).toBe(command);
    }
  });

  it('is not the desktop when the global has no invoke', async () => {
    (window as unknown as { __TAURI__?: unknown }).__TAURI__ = { core: {} };
    expect(isDesktop()).toBe(false);
    await expect(getDesktopInfo()).rejects.toBeInstanceOf(DesktopUnavailable);
  });

  it('pulls no deep link and adds no listener', () => {
    const add = vi.spyOn(window, 'addEventListener');
    const handler = vi.fn();
    const stop = onDeepLink(handler);
    expect(add).not.toHaveBeenCalled();
    stop();
    add.mockRestore();
  });
});

describe('a command the shell refuses this page', () => {
  it.each([
    ['Command reveal_path not allowed by ACL'],
    ['reveal_path not allowed on window "main", webview "main", URL: http://172.20.0.2:8300/'],
    ['Command reveal_path not found'],
  ])('is unavailable, like no shell at all: %s', async refusal => {
    fakeShell(async () => { throw refusal; });
    await expect(revealPath('/x')).rejects.toBeInstanceOf(DesktopUnavailable);
  });

  it('keeps the shell\'s own reason when the command ran and said no', async () => {
    fakeShell(async () => { throw 'That location is outside the workspace.'; });
    const failure = await revealPath('/x').catch((error: unknown) => error);
    expect(failure).not.toBeInstanceOf(DesktopUnavailable);
    expect((failure as Error).message).toBe('That location is outside the workspace.');
  });

  it('does not read another command\'s refusal as its own', async () => {
    fakeShell(async () => { throw 'Command open_in_window not allowed by ACL'; });
    const failure = await revealPath('/x').catch((error: unknown) => error);
    expect(failure).not.toBeInstanceOf(DesktopUnavailable);
  });
});

describe('deep links', () => {
  it('are pulled at once, on focus and when the shell says one waits, and never through listen', async () => {
    const links = ['bionodulo://open?w=a', null, 'bionodulo://open?w=b', 'bionodulo://open?w=c'];
    const invoke = vi.fn(async () => links.shift() ?? null);
    const { reads } = fakeShell(invoke);
    const handler = vi.fn();

    const stop = onDeepLink(handler);
    await vi.waitFor(() => expect(handler).toHaveBeenCalledWith('bionodulo://open?w=a'));
    window.dispatchEvent(new Event('focus'));
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledTimes(2));
    window.dispatchEvent(new Event('bionodulo:deep-link'));
    await vi.waitFor(() => expect(handler).toHaveBeenCalledWith('bionodulo://open?w=b'));
    expect(handler).toHaveBeenCalledTimes(2);
    expect(invoke.mock.calls.every(call => (call as unknown[])[0] === 'take_pending_deep_link')).toBe(true);

    stop();
    window.dispatchEvent(new Event('bionodulo:deep-link'));
    window.dispatchEvent(new Event('focus'));
    expect(invoke).toHaveBeenCalledTimes(3);
    expect(reads.filter(read => read !== 'core' && read !== 'core.invoke')).toEqual([]);
  });

  it('are given up quietly when the shell refuses this page', async () => {
    const invoke = vi.fn(async () => { throw 'Command take_pending_deep_link not allowed by ACL'; });
    fakeShell(invoke);
    const handler = vi.fn();
    const stop = onDeepLink(handler);
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledOnce());
    await Promise.resolve();
    expect(handler).not.toHaveBeenCalled();
    stop();
  });
});

describe('update progress', () => {
  it('comes from the shell\'s DOM event until unsubscribed', () => {
    const handler = vi.fn();
    const stop = onUpdateProgress(handler);
    window.dispatchEvent(new CustomEvent('bionodulo:update-progress', { detail: { downloaded: 5, total: 10, finished: false } }));
    window.dispatchEvent(new CustomEvent('bionodulo:update-progress', { detail: null }));
    expect(handler).toHaveBeenCalledOnce();
    expect(handler).toHaveBeenCalledWith({ downloaded: 5, total: 10, finished: false });
    stop();
    window.dispatchEvent(new CustomEvent('bionodulo:update-progress', { detail: { downloaded: 10, total: 10, finished: true } }));
    expect(handler).toHaveBeenCalledOnce();
  });
});

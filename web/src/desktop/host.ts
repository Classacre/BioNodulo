// The desktop shell, as the editor sees it.
//
// The Tauri shell serves the editor from http://127.0.0.1:<port> and grants
// that page exactly the commands of desktop/src-tauri/capabilities/spa.json
// (the contract is the "IPC boundary" section of desktop/README.md). This is
// the only module that reads window.__TAURI__ (an ESLint rule keeps it so).
//
// The shell grants the page no event permission, so nothing here listens to
// Tauri events: the shell raises DOM events on window instead, and the page
// pulls what waits for it.

/** Every command the shell grants the editor, by its Tauri name. */
export const HOST_COMMANDS = [
  'get_desktop_info',
  'check_for_update',
  'request_update_install',
  'get_local_execution_status',
  'take_pending_deep_link',
  'open_external',
  'open_in_window',
  'open_local_execution_setup',
  'reveal_path',
] as const;

export type HostCommand = (typeof HOST_COMMANDS)[number];

/**
 * There is no shell to ask, or it refused the command for this page: the
 * browser, an editor served from another address than 127.0.0.1 (the WSL
 * fallback), or an older shell without the command.
 */
export class DesktopUnavailable extends Error {
  constructor(readonly command: HostCommand) {
    super(`The desktop app does not answer "${command}" here.`);
    this.name = 'DesktopUnavailable';
  }
}

type Invoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>;

function shellInvoke(): Invoke | null {
  const invoke = (window as unknown as { __TAURI__?: { core?: { invoke?: unknown } } }).__TAURI__?.core?.invoke;
  return typeof invoke === 'function' ? (invoke as Invoke) : null;
}

/** Whether the editor runs inside the desktop shell. */
export function isDesktop(): boolean {
  return shellInvoke() !== null;
}

function errorText(error: unknown): string {
  if (typeof error === 'string') return error;
  if (error instanceof Error) return error.message;
  return String(error);
}

// Tauri answers a command no capability grants this page with "Command <name>
// not allowed ..." and one the shell does not have with "Command <name> not
// found". The shell's own refusals are sentences that never name the command.
function refusedByShell(command: HostCommand, text: string): boolean {
  return text.includes(command) && /\bnot (allowed|found)\b/.test(text);
}

async function call<T>(command: HostCommand, args?: Record<string, unknown>): Promise<T> {
  const invoke = shellInvoke();
  if (!invoke) throw new DesktopUnavailable(command);
  try {
    return (await invoke(command, args)) as T;
  } catch (error) {
    const text = errorText(error);
    if (refusedByShell(command, text)) throw new DesktopUnavailable(command);
    throw new Error(text);
  }
}

export interface DesktopInfo {
  version: string;
  backendUrl: string;
  platform: 'windows' | 'macos' | 'linux';
  /** Whether workflows can run on this computer. */
  localExecution: boolean;
  /** The two differ while the editor runs on a temporary address. */
  address: { port: number; home_port: number } | null;
}

export interface UpdateCheck {
  available: boolean;
  version?: string;
  notes?: string;
  currentVersion: string;
}

export type LocalExecutionState =
  | 'ready'
  | 'wsl-missing'
  | 'wsl-not-answering'
  | 'reboot-required'
  | 'distro-missing'
  | 'wsl-v1'
  | 'engine-missing';

export interface LocalExecutionStatus {
  supported: boolean;
  /** Windows: workflows run in a private WSL2 distribution. */
  requiresWsl: boolean;
  enabled: boolean;
  state: LocalExecutionState;
  message: string;
  userFixable: boolean;
  registered?: boolean;
}

export interface UpdateProgress {
  downloaded: number;
  /** null while the size is unknown. */
  total: number | null;
  finished: boolean;
}

export const getDesktopInfo = () => call<DesktopInfo>('get_desktop_info');

/** A failed check answers `available: false`. */
export const checkForUpdate = () => call<UpdateCheck>('check_for_update');

/**
 * The shell asks the person natively, downloads, installs and restarts the app.
 * false when they chose "Not now"; rejects when there is nothing to install or
 * the download or install failed.
 */
export const requestUpdateInstall = () => call<boolean>('request_update_install');

export const getLocalExecutionStatus = () => call<LocalExecutionStatus>('get_local_execution_status');

/** The waiting bionodulo://open link, handed out once, or null. */
export const takePendingDeepLink = () => call<string | null>('take_pending_deep_link');

/** Opens the address in the system browser; false for a scheme the shell refuses. */
export const openExternal = (url: string) => call<boolean>('open_external', { url });

/** Shows a page of the backend's own origin in a window of its own. */
export const openInWindow = (url: string, title: string) => call<void>('open_in_window', { url, title });

/**
 * Leaves the editor for the shell's local-execution page after the person
 * confirms natively: true once it opens, false when they cancelled. Windows only.
 */
export const openLocalExecutionSetup = () => call<boolean>('open_local_execution_setup');

/** Selects a file or folder of the workspace in the system file manager. */
export const revealPath = (path: string) => call<void>('reveal_path', { path });

/**
 * Calls `handler` with each bionodulo:// link the desktop app was opened with:
 * the one waiting now, and every later one, which the shell announces with the
 * DOM event bionodulo:deep-link and, when the app is brought forward, with the
 * window's focus. Outside the shell it does nothing. Returns the unsubscribe.
 */
export function onDeepLink(handler: (link: string) => void): () => void {
  if (!isDesktop()) return () => undefined;
  let active = true;
  const pull = () => {
    takePendingDeepLink()
      .then(link => { if (active && link) handler(link); })
      // Nothing waits, or the shell refuses this page: there is no link to follow.
      .catch(() => undefined);
  };
  pull();
  window.addEventListener('focus', pull);
  window.addEventListener('bionodulo:deep-link', pull);
  return () => {
    active = false;
    window.removeEventListener('focus', pull);
    window.removeEventListener('bionodulo:deep-link', pull);
  };
}

/** The download of an update the person agreed to install. Returns the unsubscribe. */
export function onUpdateProgress(handler: (progress: UpdateProgress) => void): () => void {
  const listener = (event: Event) => {
    const detail = (event as CustomEvent<UpdateProgress | null>).detail;
    if (detail && typeof detail.downloaded === 'number') handler(detail);
  };
  window.addEventListener('bionodulo:update-progress', listener);
  return () => window.removeEventListener('bionodulo:update-progress', listener);
}

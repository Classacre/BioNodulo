// Installing what a workflow needs on this computer: its environment (the
// packages of its tools) and, for the app itself, pixi. One environment
// install runs at a time per workflow; whoever asks for one while it runs
// waits for the same job. Its progress is a message that updates in place,
// so the install goes on whatever panel is open.
//
// The engine keeps its install jobs in memory only: after a restart it
// answers that it does not know the job. The wait ends then, or once the
// engine has not answered for a while, and says that the install was lost.
// Closing the progress message ends the waits on it (a Run press that was to
// start once the tools are there) and the progress is not shown again; the
// install goes on and its end is still told.

import { atom, getDefaultStore, useAtomValue } from 'jotai';
import type { TFunction } from 'i18next';
import { apiGet, apiPost } from '../../api/client';
import i18n from '../../i18n';
import { showConsole } from '../../features/layout/layoutActions';
import { logError } from '../../state/logging';
import { getNotificationsSnapshot, subscribeNotifications, toast } from '../../state/notifications';
import type { InstallJobStatus, Workflow } from '../../types';

const INSTALL_PROGRESS_MESSAGE_KEYS: Record<string, string> = {
  'Generating pixi.toml manifest...': 'resolveReport.installMessages.generatingManifest',
  'Locking dependencies with pixi (this may take a moment)...': 'resolveReport.installMessages.lockingDependencies',
  'Installing packages into environment...': 'resolveReport.installMessages.installingPackages',
  'Installation cancelled': 'resolveReport.installMessages.installationCancelled',
};

/** Translate a raw install-progress message from the backend into a localized string. */
export function installProgressMessage(
  message: string,
  t: (key: string, values?: Record<string, unknown>) => string,
): string {
  const trimmed = message.trim();
  if (!trimmed) return '';
  const resolvedMatch = /^Resolved (\d+) packages for env (.+)$/.exec(trimmed);
  if (resolvedMatch) {
    return t('resolveReport.installMessages.resolvedPackages', {
      count: Number(resolvedMatch[1]),
      env: resolvedMatch[2],
    });
  }
  const knownMessageKey = INSTALL_PROGRESS_MESSAGE_KEYS[trimmed];
  if (knownMessageKey) return t(knownMessageKey);
  const readyMatch = /^Environment (.+) ready with (\d+) packages$/.exec(trimmed);
  if (readyMatch) {
    return t('resolveReport.installMessages.environmentReady', {
      env: readyMatch[1],
      count: Number(readyMatch[2]),
    });
  }
  return trimmed;
}

/** The environment install under way, if any: for which workflow, and its latest job status. */
export interface EnvironmentInstall {
  workflowId: string;
  status: InstallJobStatus | null;
}

export const environmentInstallAtom = atom<EnvironmentInstall | null>(null);

const POLL_INTERVAL_MS = 1500;
/** Answers in a row that the engine does not know the job: it was lost (a restart). */
export const LOST_AFTER_NOT_FOUND = 3;
/** How long polls may fail in a row (the engine down or out of reach) before the install counts as lost. */
export const LOST_AFTER_SILENCE_MS = 60_000;
const TOAST_ID = 'environment-install';
const LOST_TOAST_ID = 'environment-install-lost';
const store = getDefaultStore();

type JobEnd = 'completed' | 'failed' | 'lost';

interface InstallJob {
  /** Settles when the install has ended: true once installed. */
  done: Promise<boolean>;
  /** Shows the progress message, again if it was closed; settles when the person closes it. */
  watch: () => Promise<void>;
}

const jobs = new Map<string, InstallJob>();

function t(): TFunction {
  return i18n.t.bind(i18n) as TFunction;
}

function showProgress(status: InstallJobStatus | null): void {
  const translate = t();
  const step = status ? installProgressMessage(status.message || status.current_step || '', translate) : '';
  toast.loading(translate('issues.install.environmentRunning'), {
    id: TOAST_ID,
    message: step || undefined,
    progress: status && Number.isFinite(status.percent) ? Math.max(0, Math.min(100, status.percent)) : 0,
    actions: [{ label: translate('issues.install.showLog'), onClick: showConsole, dismiss: false }],
  });
}

function isNotFound(err: unknown): boolean {
  return typeof err === 'object' && err !== null && (err as { status?: unknown }).status === 404;
}

function waitForJob(jobId: string, workflowId: string, progress: (status: InstallJobStatus) => void): Promise<JobEnd> {
  let loggedPollError = false;
  let notFound = 0;
  let failingSince: number | null = null;
  return new Promise(resolve => {
    const end = (how: JobEnd) => {
      window.clearInterval(timer);
      resolve(how);
    };
    const timer = window.setInterval(() => {
      void apiGet<InstallJobStatus>(`/manager/status/${encodeURIComponent(jobId)}`)
        .then(next => {
          notFound = 0;
          failingSince = null;
          store.set(environmentInstallAtom, { workflowId, status: next });
          progress(next);
          if (next.status === 'completed') end('completed');
          else if (next.status === 'failed' || next.status === 'cancelled') end('failed');
        })
        .catch(err => {
          // A poll that fails is retried on the next tick; one log line is enough.
          if (!loggedPollError) logError('dependencies.install.status', err);
          loggedPollError = true;
          notFound = isNotFound(err) ? notFound + 1 : 0;
          failingSince ??= Date.now();
          if (notFound >= LOST_AFTER_NOT_FOUND || Date.now() - failingSince >= LOST_AFTER_SILENCE_MS) end('lost');
        });
    }, POLL_INTERVAL_MS);
  });
}

/** Settles once the progress message, shown now, is gone without this module taking it away. */
function watchProgressMessage(): { closed: Promise<void>; release: () => void } {
  let stop = () => {};
  const closed = new Promise<void>(resolve => {
    stop = subscribeNotifications(() => {
      if (getNotificationsSnapshot().some(note => note.id === TOAST_ID)) return;
      stop();
      resolve();
    });
  });
  return { closed, release: () => stop() };
}

function startInstall(workflow: Workflow, workflowId: string): InstallJob {
  store.set(environmentInstallAtom, { workflowId, status: null });
  let latest: InstallJobStatus | null = null;
  // The progress message while it is shown; closing it hides the progress until someone waits again.
  const progress: { shown: ReturnType<typeof watchProgressMessage> | null } = { shown: null };
  const watch = (): Promise<void> => {
    if (!progress.shown) {
      showProgress(latest);
      const message = watchProgressMessage();
      progress.shown = message;
      void message.closed.then(() => { if (progress.shown === message) progress.shown = null; });
    }
    return progress.shown.closed;
  };
  const done = (async (): Promise<boolean> => {
    let end: JobEnd = 'failed';
    try {
      const data = await apiPost<{ job_id?: string }>('/manager/ensure-workflow-env', { workflow });
      // No job: nothing was left to install.
      end = data.job_id
        ? await waitForJob(data.job_id, workflowId, status => {
          latest = status;
          if (progress.shown) showProgress(status);
        })
        : 'completed';
    } catch (err) {
      logError('dependencies.install.start', err);
    } finally {
      progress.shown?.release();
      progress.shown = null;
      store.set(environmentInstallAtom, null);
      toast.dismiss(TOAST_ID);
    }
    const translate = t();
    const showLog = { label: translate('issues.install.showLog'), onClick: showConsole, dismiss: true };
    if (end === 'completed') toast.success(translate('issues.install.environmentDone'));
    else if (end === 'lost') {
      toast.error(translate('issues.install.environmentLost'), {
        id: LOST_TOAST_ID, message: translate('issues.install.environmentLostMessage'), actions: [showLog],
      });
    } else toast.error(translate('issues.install.environmentFailed'), { actions: [showLog] });
    return end === 'completed';
  })().finally(() => jobs.delete(workflowId));
  return { done, watch };
}

/**
 * Installs the environment of `workflow` and resolves true once it is
 * installed, false when the install failed, was cancelled or was lost. The
 * wait also ends, false, when the person closes the progress message or
 * `until` settles (Stop on the Run press that waits); the install goes on.
 */
export function installWorkflowEnvironment(workflow: Workflow, until?: Promise<unknown>): Promise<boolean> {
  const workflowId = workflow.id ?? '';
  let job = jobs.get(workflowId);
  if (!job) {
    job = startInstall(workflow, workflowId);
    jobs.set(workflowId, job);
  }
  const ends: Promise<boolean>[] = [job.done, job.watch().then(() => false)];
  if (until) ends.push(until.then(() => false, () => false));
  return Promise.race(ends);
}

/** The environment install of this workflow while it runs, else null. */
export function useEnvironmentInstall(workflowId: string | undefined): EnvironmentInstall | null {
  const install = useAtomValue(environmentInstallAtom);
  return install && install.workflowId === (workflowId ?? '') ? install : null;
}

/** The programs of this computer the app can install itself. */
export const INSTALLABLE_HOST_TOOLS: ReadonlySet<string> = new Set(['pixi']);

/** Installs a program this computer lacks (pixi); true once it is there. */
export async function installHostTool(tool: string): Promise<boolean> {
  const translate = t();
  if (!INSTALLABLE_HOST_TOOLS.has(tool)) return false;
  const id = `host-install-${tool}`;
  toast.loading(translate('issues.install.toolRunning', { tool }), { id });
  try {
    const data = await apiPost<{ success?: boolean; already_installed?: boolean }>('/host_status/install-pixi');
    toast.dismiss(id);
    if (data.success) {
      toast.success(translate(data.already_installed ? 'issues.install.toolAlreadyThere' : 'issues.install.toolDone', { tool }));
      return true;
    }
  } catch (err) {
    logError('hostStatus.installPixi', err);
  }
  toast.dismiss(id);
  toast.error(translate('issues.install.toolFailed', { tool }), { actions: [{ label: translate('issues.install.showLog'), onClick: showConsole, dismiss: true }] });
  return false;
}

// Installing what a workflow needs on this computer: its environment (the
// packages of its tools) and, for the app itself, pixi. One environment
// install runs at a time per workflow; whoever asks for one while it runs
// waits for the same job. Its progress is a message that updates in place,
// so the install goes on whatever panel is open.

import { atom, getDefaultStore, useAtomValue } from 'jotai';
import type { TFunction } from 'i18next';
import { apiGet, apiPost } from '../../api/client';
import i18n from '../../i18n';
import { showConsole } from '../../features/layout/layoutActions';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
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
const TOAST_ID = 'environment-install';
const store = getDefaultStore();
const jobs = new Map<string, Promise<boolean>>();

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

function waitForJob(jobId: string, workflowId: string): Promise<boolean> {
  let loggedPollError = false;
  return new Promise(resolve => {
    const timer = window.setInterval(() => {
      void apiGet<InstallJobStatus>(`/manager/status/${encodeURIComponent(jobId)}`)
        .then(next => {
          store.set(environmentInstallAtom, { workflowId, status: next });
          showProgress(next);
          if (next.status === 'completed' || next.status === 'failed' || next.status === 'cancelled') {
            window.clearInterval(timer);
            resolve(next.status === 'completed');
          }
        })
        .catch(err => {
          // A poll that fails is retried on the next tick; one log line is enough.
          if (!loggedPollError) logError('dependencies.install.status', err);
          loggedPollError = true;
        });
    }, POLL_INTERVAL_MS);
  });
}

async function runInstall(workflow: Workflow, workflowId: string): Promise<boolean> {
  store.set(environmentInstallAtom, { workflowId, status: null });
  showProgress(null);
  let ok = false;
  try {
    const data = await apiPost<{ job_id?: string }>('/manager/ensure-workflow-env', { workflow });
    // No job: nothing was left to install.
    ok = data.job_id ? await waitForJob(data.job_id, workflowId) : true;
  } catch (err) {
    logError('dependencies.install.start', err);
  } finally {
    store.set(environmentInstallAtom, null);
    toast.dismiss(TOAST_ID);
  }
  const translate = t();
  if (ok) toast.success(translate('issues.install.environmentDone'));
  else toast.error(translate('issues.install.environmentFailed'), { actions: [{ label: translate('issues.install.showLog'), onClick: showConsole, dismiss: true }] });
  return ok;
}

/**
 * Installs the environment of `workflow` and resolves true once it is
 * installed, false when the install failed or was cancelled.
 */
export function installWorkflowEnvironment(workflow: Workflow): Promise<boolean> {
  const workflowId = workflow.id ?? '';
  const running = jobs.get(workflowId);
  if (running) return running;
  const job = runInstall(workflow, workflowId).finally(() => jobs.delete(workflowId));
  jobs.set(workflowId, job);
  return job;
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

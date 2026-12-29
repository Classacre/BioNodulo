// What the editor knows of installing a workflow's tools before any install
// was asked for: whether one is under way, and the two ways to start one. The
// install itself (the job, its progress message, how a lost job ends) is
// environmentInstall.ts, loaded on the first install.

import { atom, useAtomValue } from 'jotai';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import type { InstallJobStatus, Workflow } from '../../types';

/** The environment install under way, if any: for which workflow, and its latest job status. */
export interface EnvironmentInstall {
  workflowId: string;
  status: InstallJobStatus | null;
}

export const environmentInstallAtom = atom<EnvironmentInstall | null>(null);

/** The install code could not be loaded (the app was updated meanwhile, the connection dropped): nothing was installed. */
function notLoaded(err: unknown, failedKey: string, values?: Record<string, string>): false {
  logError('dependencies.install.load', err);
  toast.error(i18n.t(failedKey, values));
  return false;
}

/**
 * Installs the environment of `workflow` and resolves true once it is
 * installed, false when the install failed, was cancelled or was lost. The
 * wait also ends, false, when the person closes the progress message or
 * `until` settles (Stop on the Run press that waits); the install goes on.
 */
export function installWorkflowEnvironment(workflow: Workflow, until?: Promise<unknown>): Promise<boolean> {
  return import('./environmentInstall').then(
    install => install.installWorkflowEnvironment(workflow, until),
    err => notLoaded(err, 'issues.install.environmentFailed'),
  );
}

/** Installs a program this computer lacks (pixi); true once it is there. */
export function installHostTool(tool: string): Promise<boolean> {
  return import('./environmentInstall').then(
    install => install.installHostTool(tool),
    err => notLoaded(err, 'issues.install.toolFailed', { tool }),
  );
}

/** The environment install of this workflow while it runs, else null. */
export function useEnvironmentInstall(workflowId: string | undefined): EnvironmentInstall | null {
  const install = useAtomValue(environmentInstallAtom);
  return install && install.workflowId === (workflowId ?? '') ? install : null;
}

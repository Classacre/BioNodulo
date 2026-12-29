// The messages that say the editor could not load something it needs: node
// details of the registry, the node catalogue, the hosted editor's cloud
// workflows. Each stays until its cause is gone, and offers the way out.
import { useEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import { ApiError } from '../api/client';
import { toast } from '../state/notifications';

export interface StartupToastsInput {
  /** Reference nodes whose details could not be loaded, by id. */
  registryRestoreFailures: Record<string, unknown>;
  retryRegistryRestore: () => void;
  catalogueError: unknown;
  refreshCatalogue: () => unknown;
  /**
   * Which failure of the hosted editor to load its cloud workflows is in
   * effect, 0 for none. Another number is another failure: it is said again
   * even when the message of an earlier one was dismissed.
   */
  cloudLoadFailure: number;
  newCloudWorkflow: () => unknown;
  t: TFunction;
}

export function useStartupToasts({
  registryRestoreFailures, retryRegistryRestore, catalogueError, refreshCatalogue, cloudLoadFailure, newCloudWorkflow, t,
}: StartupToastsInput): void {
  useEffect(() => {
    const failedIds = Object.keys(registryRestoreFailures);
    if (failedIds.length === 0) {
      toast.dismiss('registry-node-restore-error');
      return;
    }
    toast.show({
      id: 'registry-node-restore-error', tone: 'error', dismissible: true, duration: 0,
      title: t('registry.restoreErrorTitle'),
      message: t('registry.restoreErrorMessage', { count: failedIds.length }),
      actions: [{ label: t('registry.retry'), onClick: retryRegistryRestore, dismiss: true }],
    });
  }, [registryRestoreFailures, retryRegistryRestore, t]);

  // An empty or failed catalogue strips node ports and drops every link (the
  // nodes draw but nothing connects), so the failure is said and stays, with a
  // retry; a 401 or 403 means the editor's session is not signed in. The
  // catalogue keeps its last good value, so a loaded canvas stays as it is.
  const catalogueErrorShownRef = useRef(false);
  useEffect(() => {
    if (!catalogueError) {
      catalogueErrorShownRef.current = false;
      toast.dismiss('object-info-error');
      return;
    }
    if (catalogueErrorShownRef.current) return;
    catalogueErrorShownRef.current = true;
    const status = catalogueError instanceof ApiError ? catalogueError.status : 0;
    const isAuth = status === 401 || status === 403;
    toast.show({
      id: 'object-info-error',
      tone: 'error',
      dismissible: true,
      duration: 0,
      title: isAuth ? t('objectInfo.authErrorTitle') : t('objectInfo.loadErrorTitle'),
      message: isAuth ? t('objectInfo.authErrorMessage') : t('objectInfo.loadErrorMessage'),
      actions: [
        {
          label: t('objectInfo.retry'),
          onClick: () => { catalogueErrorShownRef.current = false; void refreshCatalogue(); },
          dismiss: true,
        },
      ],
    });
  }, [catalogueError, refreshCatalogue, t]);

  useEffect(() => {
    if (!cloudLoadFailure) {
      toast.dismiss('cloud-workflow-load-error');
      return;
    }
    toast.show({
      id: 'cloud-workflow-load-error', tone: 'error', duration: 0, dismissible: true,
      title: t('cloudSave.loadFailedTitle'),
      message: t('cloudSave.loadFailedMessage'),
      actions: [{ label: t('cloudSave.newWorkflow'), onClick: () => void newCloudWorkflow(), dismiss: true }],
    });
  }, [cloudLoadFailure, newCloudWorkflow, t]);
}

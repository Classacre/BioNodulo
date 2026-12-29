// Whose browser storage this page uses: the cloud member scope of the
// configuration, the storage scope that follows from it, and the owner epoch
// that work started for one owner checks before it writes.
import { useLayoutEffect, useMemo, useRef } from 'react';
import { getDefaultStore } from 'jotai';
import { useOwnRunStorage } from '../features/runs/runOwnership';
import { workflowDocuments } from '../features/workflow/documents';
import type { CloudConfig } from '../state/appAtoms';
import { browserStorageScopeAtom, useOwnershipEpoch } from '../state/ownership';
import { resolveBrowserStorageScope, type BrowserStorageScope } from '../utils/browserStorageScope';
import { useCloudMemberScope, type CloudMemberScope } from './useCloudMemberScope';

export interface StorageOwner {
  memberScope: CloudMemberScope;
  scope: BrowserStorageScope;
  /** The owner epoch; a new object whenever the owner changes. */
  owner: object;
  /** The owner as it is now, for work that started for an earlier one. */
  ownerRef: { readonly current: object };
}

export function useStorageOwner(cloudConfig: CloudConfig | null, accountId: string | null): StorageOwner {
  const memberScope = useCloudMemberScope(cloudConfig);
  const scope = useMemo(
    () => resolveBrowserStorageScope(cloudConfig, memberScope.guestInvite !== null),
    [cloudConfig, memberScope.guestInvite],
  );
  const owner = useOwnershipEpoch(scope.identity, accountId, memberScope.guestInvite);
  const ownerRef = useRef(owner);
  ownerRef.current = owner;
  useOwnRunStorage(scope.storageSuffix);
  useLayoutEffect(() => {
    getDefaultStore().set(browserStorageScopeAtom, scope);
    workflowDocuments.setStorageScope(scope);
  }, [scope]);
  return { memberScope, scope, owner, ownerRef };
}

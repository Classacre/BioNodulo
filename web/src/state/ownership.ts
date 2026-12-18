// Who the browser storage the editor reads and writes belongs to. Work that
// outlives a render (a prompt, a download, an undo step) checks that the owner
// it started for is still the owner before it touches that storage.
import { useRef } from 'react';
import { atom } from 'jotai';
import { resolveBrowserStorageScope, type BrowserStorageScope } from '../utils/browserStorageScope';

/** Opaque epoch: returning to the same owner never revives an older closure. */
export function useOwnershipEpoch(identity: string, accountId: string | null, invite: unknown): object {
  const current = useRef({ identity, accountId, invite });
  if (current.current.identity !== identity || current.current.accountId !== accountId || current.current.invite !== invite) {
    current.current = { identity, accountId, invite };
  }
  return current.current;
}

/**
 * The browser storage the editor works in now: the account and team the page
 * acts for, or none (blocked) before that is known and for a guest. Published
 * by the shell; nothing is read from or written to a scope that is not this one.
 */
export const browserStorageScopeAtom = atom<BrowserStorageScope>(resolveBrowserStorageScope(null));

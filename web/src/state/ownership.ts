// Who the browser storage the editor reads and writes belongs to. Work that
// outlives a render (a prompt, a download, an undo step) checks that the owner
// it started for is still the owner before it touches that storage.
import { useRef } from 'react';

/** Opaque epoch: returning to the same owner never revives an older closure. */
export function useOwnershipEpoch(identity: string, accountId: string | null, invite: unknown): object {
  const current = useRef({ identity, accountId, invite });
  if (current.current.identity !== identity || current.current.accountId !== accountId || current.current.invite !== invite) {
    current.current = { identity, accountId, invite };
  }
  return current.current;
}

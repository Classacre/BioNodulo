// The command palette's body, Quick Add's popover and the search behind them
// are one part that loads with the first node search. It is fetched ahead once
// the editor is on screen and the browser is idle, so an opening seldom waits;
// one that does keeps what is typed (components/ui/PendingSearch.tsx).
import { useEffect, useSyncExternalStore } from 'react';
import { logError } from '../../state/logging';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';

type NodeSearches = typeof import('./nodeSearches');

let searches: NodeSearches | null = null;
let load: Promise<void> | null = null;
const listeners = new Set<() => void>();

/** The part once it has arrived, else null. */
export const nodeSearches = (): NodeSearches | null => searches;

/** Asks for the part, once while it is on its way or there. Rejects when it could not be fetched; the next call asks again. */
export function loadNodeSearches(): Promise<void> {
  load ??= import('./nodeSearches').then(module => {
    searches = module;
    listeners.forEach(listener => listener());
  }, error => {
    load = null;
    logError('nodeSearch.load', error);
    throw error;
  });
  return load;
}

/** Nobody asked for it yet, so a failure is not told: the first opening asks again and tells it. */
export function loadNodeSearchesWhenIdle(): void {
  const start = () => { loadNodeSearches().catch(() => undefined); };
  if (typeof window.requestIdleCallback === 'function') window.requestIdleCallback(start, { timeout: 5000 });
  else window.setTimeout(start, 1000);
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

/** The part for a search that is open; one that cannot be fetched is told, with Reload, and `onFailed` closes the search. */
export function useNodeSearches(onFailed: () => void): NodeSearches | null {
  const current = useSyncExternalStore(subscribe, nodeSearches, nodeSearches);
  useEffect(() => {
    if (searches) return;
    let open = true;
    loadNodeSearches().catch(error => {
      if (!open) return;
      notifyCodeLoadFailure(error);
      onFailed();
    });
    return () => { open = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- asked for once per opening
  }, []);
  return current;
}

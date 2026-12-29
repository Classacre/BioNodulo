// The library that finds a node by a mistyped name. It is loaded when a node
// search is first used, not with the editor: every other kind of match works
// without it, and an open search lists its matches once it is there.
import { useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react';
import type Fuse from 'fuse.js';
import { logError } from '../../state/logging';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';

export type FuzzyMatcherState = 'idle' | 'loading' | 'ready' | 'failed';

let state: FuzzyMatcherState = 'idle';
let Matcher: typeof Fuse | null = null;
let load: Promise<void> | undefined;
const listeners = new Set<() => void>();

function become(next: FuzzyMatcherState): void {
  state = next;
  listeners.forEach(listener => listener());
}

/** The matcher's class once it has arrived, else null. */
export function fuzzyMatcher(): typeof Fuse | null {
  return Matcher;
}

/** Asks for the matcher, once. Never rejects: a failure is logged and told, with Reload. */
export function loadFuzzyMatcher(): Promise<void> {
  if (!load) {
    become('loading');
    load = import('fuse.js').then(module => {
      Matcher = module.default;
      become('ready');
    }, error => {
      logError('nodeSearch.fuzzyMatcher', error);
      notifyCodeLoadFailure(error);
      become('failed');
    });
  }
  return load;
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
const getState = () => state;

/**
 * Where the matcher stands, for a search that lists again when it arrives and
 * does not say that nothing matches before. It is asked for once `wanted`;
 * the render before that request already reads 'loading'.
 */
export function useFuzzyMatcher(wanted = true): FuzzyMatcherState {
  useEffect(() => { if (wanted) void loadFuzzyMatcher(); }, [wanted]);
  const current = useSyncExternalStore(subscribe, getState, getState);
  return wanted && current === 'idle' ? 'loading' : current;
}

/**
 * Enter pressed on a mistyped name before the matcher is there, when nothing
 * is listed that it could act on: it is kept and acts once, through
 * `addFirst`, on the list drawn after the matcher has arrived or failed. A
 * change of the query drops it, and so does closing the search.
 * `typed` is the query in the box, `listed` the one the list is drawn for.
 */
export function useKeptEnter(matcher: FuzzyMatcherState, typed: string, listed: string, addFirst: () => void) {
  const kept = useRef<string | null>(null);
  // As of the last commit, which a key handler may just have forced with flushSync.
  const latest = useRef({ matcher, typed });
  useLayoutEffect(() => { latest.current = { matcher, typed }; });
  useEffect(() => {
    if (kept.current === null) return;
    if (kept.current !== typed) {
      kept.current = null;
    } else if (matcher !== 'loading' && listed === typed) {
      kept.current = null;
      addFirst();
    }
  });
  return {
    keep: () => { if (latest.current.matcher === 'loading' && latest.current.typed) kept.current = latest.current.typed; },
    drop: () => { kept.current = null; },
  };
}

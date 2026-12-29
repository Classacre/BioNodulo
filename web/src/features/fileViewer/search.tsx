// What the views share to find a text and to mark it.
import { useMemo, type ReactNode } from 'react';

/** Hits a search counts and goes through. A letter is found a million times in a large table. */
export const MAX_HITS = 10_000;

/** What the tool row knows of the search in the view below it. */
export interface Finding {
  query: string;
  /** The hit the person is at, from 0. */
  current: number;
  /** Called with the number of hits, whenever it is worked out again. */
  onHits: (hits: number) => void;
}

/** Finds `query` as it is written, capital or small; null when there is nothing to find. */
export function finder(query: string): RegExp | null {
  return query ? new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi') : null;
}

export function Marked({ text, query, current = false }: { text: string; query: string; current?: boolean }): ReactNode {
  return useMemo(() => {
    const find = finder(query);
    if (!find) return text;
    const parts: ReactNode[] = [];
    let at = 0;
    for (const hit of text.matchAll(find)) {
      parts.push(text.slice(at, hit.index), <mark key={hit.index} data-current={current || undefined}>{hit[0]}</mark>);
      at = hit.index + hit[0].length;
    }
    return parts.length ? [...parts, text.slice(at)] : text;
  }, [text, query, current]);
}

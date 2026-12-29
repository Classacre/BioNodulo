// What the views share to find a text and to mark it.
import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import '../../i18n/locales/en-surfaces/fileViewer';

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

/**
 * The search of the window that holds `root`: its field for the tool row, and
 * what the view needs of it. `editing`: an edit that changes the number of hits
 * does not lead back to the first.
 */
export function useFinding(root: RefObject<HTMLElement | null>, editing = false): { finding: Finding; field: ReactNode } {
  const { t, i18n } = useTranslation();
  const [typed, setTyped] = useState('');
  const query = useDeferredValue(typed);
  const [hits, setHits] = useState(0);
  const [current, setCurrent] = useState(0);
  const onHits = useCallback((count: number) => {
    setHits(count);
    setCurrent(at => (editing ? Math.min(at, Math.max(0, count - 1)) : 0));
  }, [editing]);
  const go = (by: number) => { if (hits) setCurrent(at => (at + by + hits) % hits); };
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    // The browser finds only what is drawn, which is what is in sight.
    const area = root.current?.closest<HTMLElement>('[role="dialog"]') ?? root.current;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'f' || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || !input.current) return;
      event.preventDefault();
      event.stopPropagation();
      input.current.select();
      input.current.focus();
    };
    area?.addEventListener('keydown', onKey);
    return () => area?.removeEventListener('keydown', onKey);
  }, [root]);

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    go(event.shiftKey ? -1 : 1);
  };
  const number = (value: number) => value.toLocaleString(i18n.language);
  const field = (
    <div className="file-viewer-search">
      <input
        ref={input} type="search" value={typed} placeholder={t('fileViewer.search')} aria-label={t('fileViewer.search')}
        onChange={event => { setTyped(event.target.value); setCurrent(0); }} onKeyDown={onKeyDown}
      />
      {query && (
        <span className="file-viewer-hits" role="status">
          {hits === 0 ? t('fileViewer.noHits') : t('fileViewer.hit', { current: number(current + 1), total: hits >= MAX_HITS ? `${number(MAX_HITS)}+` : number(hits) })}
        </span>
      )}
      <button type="button" className="btn btn-icon btn-sm" disabled={!hits} title={t('fileViewer.previousHit')} aria-label={t('fileViewer.previousHit')} onClick={() => go(-1)}><Icon name="chevronUp" size={12} /></button>
      <button type="button" className="btn btn-icon btn-sm" disabled={!hits} title={t('fileViewer.nextHit')} aria-label={t('fileViewer.nextHit')} onClick={() => go(1)}><Icon name="chevronDown" size={12} /></button>
    </div>
  );
  return { finding: { query, current, onHits }, field };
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

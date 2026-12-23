// Quick Add: the node search that opens at the pointer on the canvas (see
// features/canvasInput/quickAdd.ts for what opens it). The caret is in the
// search box from the start; arrows choose a row, Enter adds it, Escape
// closes. A search opened from a dangling link lists only the nodes that fit
// the link's type, under a chip that lifts the filter.
import '../../i18n/locales/en-surfaces/quickAdd';
import {
  useEffect, useId, useLayoutEffect, useMemo, useRef, useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { useReactFlow } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import type { NodeMetadata } from '../../types';
import { typeColor } from '../../utils/typeColors';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { useNodeUsageStats, useRecentNodes } from '../../utils/nodeSearch';
import { bookmarkedNodeIds, subscribeNodeBookmarks } from '../../state/nodeBookmarks';
import { useFuzzyMatcher, useKeptEnter } from '../../features/nodeSearch/fuzzyMatcher';
import { getNodeIndex } from '../../features/nodeSearch/nodeIndex';
import { searchNodes, type MatchRange, type SearchNodesOptions } from '../../features/nodeSearch/searchNodes';
import HighlightedText from '../../features/nodeSearch/HighlightedText';
import { closeQuickAdd, quickAddPosition, type QuickAddState } from '../../features/canvasInput/quickAdd';
import Icon from '../ui/Icon';
import type { TypedAhead } from '../ui/PendingSearch';
import { canvasArea, EDGE_ROOM, MAX_HEIGHT, useQuickAddLeft, WIDTH, type QuickAddProps } from './quickAddFrame';

/** At most this many rows; the top of a ranked list is the useful part. */
export const QUICK_ADD_LIMIT = 30;
const RECENT_SHOWN = 6;
// The stored list is the Nodes panel's; asking for fewer would cut it down
// for the panel on the next add.
const RECENT_KEPT = 20;

type Section = 'recent' | 'favourites' | 'fits' | 'results';

interface Row {
  meta: NodeMetadata;
  matches: readonly MatchRange[];
  section: Section;
}

const NO_MATCHES: readonly MatchRange[] = [];
const SECTION_KEYS: Record<Exclude<Section, 'results'>, string> = {
  recent: 'quickAdd.recent',
  favourites: 'quickAdd.favourites',
  fits: 'quickAdd.fits',
};

/** A type every port takes: filtering by it would leave every node in. */
const isOpenType = (type: string) => !type || type === '*' || type.toUpperCase() === 'ANY';

/** The open search. It starts from what was typed while its code was on its way (`typed`). */
export function QuickAddPopover({ request, objectInfo, hostRef, onAdd, typed }: QuickAddProps & {
  request: QuickAddState; typed: TypedAhead;
}) {
  const { t } = useTranslation();
  const rf = useReactFlow();
  const listId = useId();
  const popoverRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState(typed.text);
  const pending = request.pending;
  const chipType = pending && !isOpenType(pending.dataType) ? pending.dataType : null;
  const [filtered, setFiltered] = useState(chipType !== null);
  const typeFilter = useMemo<Pick<SearchNodesOptions, 'accepts' | 'produces'>>(() => {
    if (!filtered || !chipType || !pending) return {};
    return pending.handleType === 'source' ? { accepts: chipType } : { produces: chipType };
  }, [filtered, chipType, pending]);

  const { recentNodes, rememberNode } = useRecentNodes(objectInfo, { limit: RECENT_KEPT });
  const { usageCounts, recordNodeUsage } = useNodeUsageStats(objectInfo);
  const [bookmarks, setBookmarks] = useState(bookmarkedNodeIds);
  useEffect(() => subscribeNodeBookmarks(() => setBookmarks(bookmarkedNodeIds())), []);

  const index = useMemo(() => getNodeIndex(objectInfo), [objectInfo]);
  const matcher = useFuzzyMatcher();
  const trimmed = query.trim();
  const rows = useMemo<Row[]>(() => {
    if (trimmed) {
      return searchNodes(index, trimmed, { ...typeFilter, limit: QUICK_ADD_LIMIT, usage: usageCounts })
        .map(match => ({ meta: match.meta, matches: match.matches, section: 'results' }));
    }
    const filtering = Boolean(typeFilter.accepts || typeFilter.produces);
    const fits = filtering ? searchNodes(index, '', typeFilter).map(match => match.meta) : [];
    const fitting = filtering ? new Set(fits.map(meta => meta.id)) : null;
    const listed = new Set<string>();
    const out: Row[] = [];
    const add = (meta: NodeMetadata, section: Section) => {
      if (out.length >= QUICK_ADD_LIMIT || listed.has(meta.id) || (fitting && !fitting.has(meta.id))) return;
      listed.add(meta.id);
      out.push({ meta, matches: NO_MATCHES, section });
    };
    recentNodes.slice(0, RECENT_SHOWN).forEach(meta => add(meta, 'recent'));
    [...bookmarks]
      .map(id => objectInfo[id])
      .filter((meta): meta is NodeMetadata => Boolean(meta))
      .sort((a, b) => a.display_name.localeCompare(b.display_name))
      .forEach(meta => add(meta, 'favourites'));
    fits.forEach(meta => add(meta, 'fits'));
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- searched again once the typo matcher has arrived
  }, [trimmed, index, typeFilter, usageCounts, recentNodes, bookmarks, objectInfo, matcher]);

  // A new list starts at its first row, which is what Enter adds. A chosen row
  // is known by its node: typo matches that arrive later move the rows.
  const listKey = `${trimmed}\n${filtered}`;
  const [active, setActive] = useState<{ list: string; id: string } | null>(null);
  const activeRow = active?.list === listKey ? Math.max(0, rows.findIndex(row => row.meta.id === active.id)) : 0;
  const choose = (row: number) => setActive({ list: listKey, id: rows[row].meta.id });

  useEffect(() => {
    const option = listRef.current?.querySelector<HTMLElement>(`[data-row="${activeRow}"]`);
    option?.scrollIntoView?.({ block: 'nearest' });
  }, [activeRow, rows]);

  // The recent list and the usage counts are stored when this renders again,
  // so the search closes after that render rather than at once.
  const [closing, setClosing] = useState(false);
  const add = (meta: NodeMetadata) => {
    if (closing) return;
    rememberNode(meta);
    recordNodeUsage(meta);
    setClosing(true);
    onAdd(meta, request);
  };
  useLayoutEffect(() => { if (closing) closeQuickAdd(); }, [closing]);
  const keptEnter = useKeptEnter(matcher, trimmed, trimmed, () => { if (rows.length) add(rows[0].meta); });
  // What was pressed while this part loaded, once and in its order.
  useEffect(() => {
    const { moves, enter } = typed;
    typed.moves = 0;
    typed.enter = false;
    const row = rows.length ? ((activeRow + moves) % rows.length + rows.length) % rows.length : -1;
    if (row >= 0 && row !== activeRow) choose(row);
    if (enter) {
      if (row >= 0) add(rows[row].meta);
      else keptEnter.keep();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on the first list
  }, []);

  // The caret is in the search box from the start.
  useLayoutEffect(() => { inputRef.current?.focus({ preventScroll: true }); }, []);

  // Beside the pointer, inside the canvas and off what covers it, as tall as
  // its rows need up to MAX_HEIGHT; placed again whenever the list changes,
  // so one opened upwards stays above the pointer.
  const anchor = request.screen ?? rf.flowToScreenPosition(request.flow);
  const [place, setPlace] = useState<{ x: number; y: number; maxHeight: number } | null>(null);
  const showChip = Boolean(chipType && filtered);
  useLayoutEffect(() => {
    const popover = popoverRef.current;
    if (!popover) return;
    const list = listRef.current;
    const { area, covers } = canvasArea(hostRef.current);
    const wanted = popover.offsetHeight + (list ? list.scrollHeight - list.clientHeight : 0);
    const tallest = Math.min(MAX_HEIGHT, Math.max(0, area.bottom - area.top - EDGE_ROOM));
    const height = Math.min(wanted, tallest);
    const at = quickAddPosition({ x: anchor.x, y: anchor.y }, { width: WIDTH, height }, area, covers, tallest);
    if (!place || place.x !== at.x || place.y !== at.y || place.maxHeight !== at.height) {
      setPlace({ x: at.x, y: at.y, maxHeight: at.height });
    }
  }, [anchor.x, anchor.y, rows.length, showChip, hostRef, place]);

  const onBlur = useQuickAddLeft(popoverRef);

  // Keys typed here are the search's: none of them reaches a canvas shortcut.
  const onKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    event.stopPropagation();
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      closeQuickAdd();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      keptEnter.drop();
      if (rows.length) choose((activeRow + (event.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length);
    } else if (event.key === 'Enter' && event.target === inputRef.current) {
      event.preventDefault();
      const row = rows[activeRow];
      if (row) add(row.meta);
      else keptEnter.keep();
    }
  };

  const removeFilter = () => {
    setFiltered(false);
    inputRef.current?.focus({ preventScroll: true });
  };

  const otherCategory = t('nodeLibrary.otherCategory');
  const optionId = (row: number) => `${listId}-option-${row}`;
  const groups: { section: Section; rows: number[] }[] = [];
  rows.forEach((row, at) => {
    const last = groups[groups.length - 1];
    if (last?.section === row.section) last.rows.push(at);
    else groups.push({ section: row.section, rows: [at] });
  });
  const chipLabel = chipType && pending
    ? t(pending.handleType === 'source' ? 'quickAdd.accepts' : 'quickAdd.produces', { type: chipType })
    : '';
  const empty = trimmed ? t('quickAdd.noMatches', { query: trimmed }) : t('quickAdd.typeToSearch');

  if (closing) return null;
  return (
    <div
      ref={popoverRef}
      className={typed.drawn ? 'quick-add is-carried-on' : 'quick-add'}
      role="dialog"
      aria-label={t('quickAdd.title')}
      data-overlay="true"
      style={{
        left: place?.x ?? anchor.x, top: place?.y ?? anchor.y, width: WIDTH,
        maxHeight: place?.maxHeight ?? MAX_HEIGHT,
      }}
      onKeyDown={onKeyDown}
      onBlur={onBlur}
      // A press on the search's own surface keeps the caret where it is.
      onMouseDown={event => {
        if (!(event.target instanceof Element) || !event.target.closest('input, button')) event.preventDefault();
      }}
    >
      <div className="quick-add-search">
        <Icon name="search" size={14} />
        <input
          ref={inputRef}
          className="quick-add-input"
          value={query}
          onChange={event => setQuery(event.target.value)}
          placeholder={t('quickAdd.placeholder')}
          aria-label={t('quickAdd.searchAria')}
          role="combobox"
          aria-expanded="true"
          aria-autocomplete="list"
          aria-controls={listId}
          aria-activedescendant={rows.length ? optionId(activeRow) : undefined}
          autoComplete="off"
          spellCheck={false}
        />
      </div>
      {showChip && chipType && (
        <div className="quick-add-filters">
          <span className="quick-add-chip" style={{ ['--quick-add-type-color' as string]: typeColor(chipType) }}>
            <span className="quick-add-chip-dot" aria-hidden="true" />
            <span className="quick-add-chip-label">{chipLabel}</span>
            <button
              type="button"
              className="quick-add-chip-remove"
              aria-label={t('quickAdd.removeFilter', { filter: chipLabel })}
              title={t('quickAdd.removeFilter', { filter: chipLabel })}
              onClick={removeFilter}
            >
              <Icon name="close" size={10} />
            </button>
          </span>
        </div>
      )}
      <div ref={listRef} id={listId} className="quick-add-list" role="listbox" aria-label={t('quickAdd.resultsAria')}>
        {groups.map(group => {
          const headId = `${listId}-${group.section}`;
          const options = group.rows.map(at => {
            const { meta, matches } = rows[at];
            return (
              <div
                key={meta.id}
                id={optionId(at)}
                data-row={at}
                role="option"
                aria-selected={at === activeRow}
                aria-setsize={rows.length}
                aria-posinset={at + 1}
                className={`quick-add-option${at === activeRow ? ' is-active' : ''}`}
                onMouseDown={event => event.preventDefault()}
                onMouseMove={() => { if (at !== activeRow) choose(at); }}
                onClick={() => add(meta)}
              >
                <span className="quick-add-option-head">
                  <HighlightedText className="quick-add-option-title" text={meta.display_name} ranges={matches} />
                  <span className="quick-add-option-category">{nodeCategoryDisplayLabel(meta.category, t, otherCategory)}</span>
                </span>
                <span className="quick-add-option-desc">{meta.description || meta.id}</span>
              </div>
            );
          });
          if (group.section === 'results') return options;
          return (
            <div key={group.section} role="group" aria-labelledby={headId}>
              <div id={headId} role="presentation" className="quick-add-section">{t(SECTION_KEYS[group.section])}</div>
              {options}
            </div>
          );
        })}
        {rows.length === 0 && !(trimmed && matcher === 'loading') && <div className="quick-add-empty" role="presentation">{empty}</div>}
      </div>
      <div className="quick-add-footer">{t('quickAdd.hint')}</div>
    </div>
  );
}

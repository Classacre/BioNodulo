import { lazy, memo, Suspense, useCallback, useDeferredValue, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal, flushSync } from 'react-dom';
import type { KeyboardEvent, MouseEvent } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useAtomValue } from 'jotai';
import type { ObjectInfo, NodeMetadata } from '../../types';
import { apiGet } from '../../api/client';
import {
  DEFAULT_OPEN_NODE_CATEGORIES, canonicalNodeCategory, compareNodeCategories, findNodeCategory, nodeCategoryDisplayLabel,
} from '../../utils/nodeCategories';
import { useNodeSearch, useRecentNodes, useNodeUsageStats } from '../../utils/nodeSearch';
import HighlightedText from '../../features/nodeSearch/HighlightedText';
import type { MatchRange } from '../../features/nodeSearch/searchNodes';
import { setNodeSearchMounted, takeNodeSearchTyping } from '../../features/nodeSearch/typeahead';
import { bookmarkedNodeIds, subscribeNodeBookmarks, toggleNodeBookmark } from '../../state/nodeBookmarks';
import { formatKeybinding, normalizeKeybinding } from '../../state/keybindings';
import Icon from '../ui/Icon';
import VirtualList from '../ui/VirtualList';
import { SkeletonList } from '../ui/Skeleton';
import { Spinner } from '../ui';
import ContextMenu, { type MenuItem } from '../canvas/ContextMenu';
import { nodeSearchFocusAtom } from '../../state/uiAtoms';

const BiotoolsRegistryPanel = lazy(() => import('./BiotoolsRegistryPanel'));
const ToolAtlas = lazy(() => import('../modals/ToolAtlas'));

interface NodeLibraryPanelProps {
  objectInfo: ObjectInfo;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  onAddNode: (meta: NodeMetadata) => void;
  onAddGeneratedNode: (nodeId: string) => Promise<void>;
  onClose: () => void;
}

type LibraryTab = 'all' | 'favourites' | 'recent';
const TABS: readonly LibraryTab[] = ['all', 'favourites', 'recent'];
const TAB_LABEL_KEYS: Record<LibraryTab, string> = {
  all: 'nodeLibrary.tabAll',
  favourites: 'nodeLibrary.tabFavourites',
  recent: 'nodeLibrary.tabRecent',
};

// Results listed for a query before the "Show all" row; the rest are one
// click away. A ranked list's useful part is its top.
const RESULT_LIMIT = 100;
const RECENT_LIMIT = 20;

// Favourites the active row from the search box, where the star is out of
// reach of the keyboard: a list's options hold no controls of their own.
const FAVOURITE_KEY = 'Mod+D';
const isFavouriteKey = (event: KeyboardEvent<HTMLInputElement>) => (
  (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'd'
);
/** The key as this platform writes it: Ctrl+D, or ⌘D on a Mac. */
const favouriteKeyLabel = () => formatKeybinding(normalizeKeybinding(FAVOURITE_KEY) ?? FAVOURITE_KEY);

function safeNodeDomId(scope: string, id: string): string {
  return `${scope}-${id.replace(/[^a-zA-Z0-9_-]/g, '-')}`;
}

/**
 * The library's name for a category: the table's label, or for a category
 * the table does not know, its id made readable ("custom_tools" reads
 * "Custom tools").
 */
function categoryLabel(category: string | undefined, t: TFunction): string {
  if (!category || category === 'Other' || findNodeCategory(category)) {
    return nodeCategoryDisplayLabel(category, t, t('nodeLibrary.otherCategory'));
  }
  const spaced = category.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

// Fixed row heights for the windowed list (see .node-library-row in
// index.css): a category header with the gap above it, a node row with the
// gap below it, and the "Show all" row.
const HEADER_ROW_HEIGHT = 33;
const NODE_ROW_HEIGHT = 52;
const MORE_ROW_HEIGHT = 36;

type LibraryRow =
  | { kind: 'header'; key: string; category: string; count: number; expanded: boolean }
  | { kind: 'node'; key: string; meta: NodeMetadata; matches: readonly MatchRange[]; showCategory: boolean; usageCount?: number }
  | { kind: 'more'; key: string; total: number };

const rowHeight = (row: LibraryRow) => row.kind === 'header' ? HEADER_ROW_HEIGHT : row.kind === 'more' ? MORE_ROW_HEIGHT : NODE_ROW_HEIGHT;
const rowKey = (row: LibraryRow) => row.key;
const isNodeRow = (row: LibraryRow) => row.kind === 'node';
const NO_MATCHES: readonly MatchRange[] = [];

interface PortPreview { name: string; type: string }

function collectPorts(meta: NodeMetadata): { inputs: PortPreview[]; outputs: PortPreview[] } {
  const inputsMap = {
    ...(meta.input_types?.required || {}),
    ...(meta.input_types?.optional || {}),
  } as Record<string, { type?: string } | unknown>;
  const inputs: PortPreview[] = Object.entries(inputsMap).map(([name, spec]) => ({
    name,
    type: (spec as { type?: string })?.type || 'ANY',
  }));
  const outputs: PortPreview[] = (meta.return_types || []).map((type, index) => ({
    name: (meta.return_names && meta.return_names[index]) || type || `out${index + 1}`,
    type: type || 'ANY',
  }));
  return { inputs, outputs };
}

const NodeLibraryResult = memo(function NodeLibraryResult({
  meta,
  matches,
  active,
  position,
  setSize,
  showCategory,
  usageCount,
  bookmarked,
  onChoose,
  onFocus,
  onToggleBookmark,
}: {
  meta: NodeMetadata;
  matches: readonly MatchRange[];
  active: boolean;
  /** Place among the node rows of the list, from 1, and their number, for assistive technology. */
  position: number;
  setSize: number;
  showCategory: boolean;
  usageCount?: number;
  bookmarked?: boolean;
  onChoose: (meta: NodeMetadata) => void;
  onFocus: (id: string) => void;
  onToggleBookmark: (meta: NodeMetadata) => void;
}) {
  const { t } = useTranslation();
  const tools = meta.requires_external_tools || [];
  const domId = safeNodeDomId('node-library-result', meta.id);
  const [showPreview, setShowPreview] = useState(false);
  const hoverTimer = useRef<number | null>(null);

  // 350ms hover delay so the preview doesn't flash up while a user is
  // scanning the list. Cleared on leave / unmount.
  const scheduleShow = () => {
    if (hoverTimer.current) window.clearTimeout(hoverTimer.current);
    hoverTimer.current = window.setTimeout(() => setShowPreview(true), 350);
  };
  const cancelShow = () => {
    if (hoverTimer.current) {
      window.clearTimeout(hoverTimer.current);
      hoverTimer.current = null;
    }
    setShowPreview(false);
  };
  useEffect(() => () => {
    if (hoverTimer.current) window.clearTimeout(hoverTimer.current);
  }, []);

  const ports = useMemo(() => collectPorts(meta), [meta]);
  const addLabel = t('nodeLibrary.addNodeTitle', { name: meta.display_name });

  const favouriteKey = favouriteKeyLabel();

  // The row is an option of the list the search box drives. An option holds
  // no controls: a click anywhere on it adds the node, the star is a mouse
  // target with a key of its own (FAVOURITE_KEY) in the search box, and the
  // plus only shows that a click adds. A press keeps the caret in the search
  // box, so the keyboard carries on from the row that was clicked.
  return (
    <div
      id={domId}
      role="option"
      aria-selected={active}
      aria-setsize={setSize}
      aria-posinset={position}
      aria-labelledby={`${domId}-name`}
      aria-describedby={bookmarked ? `${domId}-desc ${domId}-favourite` : `${domId}-desc`}
      className={`node-library-option${active ? ' is-active' : ''}`}
      onMouseDown={event => event.preventDefault()}
      onClick={() => onChoose(meta)}
      onMouseEnter={() => { onFocus(meta.id); scheduleShow(); }}
      onMouseLeave={cancelShow}
    >
      <div
        className="node-search-result node-library-result"
        title={usageCount
          ? t('nodeLibrary.addNodeUsedTitle', { name: meta.display_name, count: usageCount })
          : addLabel}
      >
        <span className="node-search-result-main">
          <span className="node-search-result-head">
            <HighlightedText id={`${domId}-name`} className="node-search-result-title" text={meta.display_name} ranges={matches} />
            {usageCount !== undefined && usageCount > 0 && (
              <span className="node-usage-badge" aria-label={t('nodeLibrary.usedTimes', { count: usageCount })}>
                {usageCount}×
              </span>
            )}
            {showCategory && <span className="node-search-result-category">{categoryLabel(meta.category, t)}</span>}
          </span>
          <span id={`${domId}-desc`} className="node-search-result-desc">{meta.description || meta.id}</span>
        </span>
      </div>
      {bookmarked && <span id={`${domId}-favourite`} hidden>{t('nodeLibrary.favourite')}</span>}
      <span
        aria-hidden="true"
        className={`node-bookmark-toggle ${bookmarked ? 'is-on' : ''}`}
        onClick={event => {
          event.stopPropagation();
          onToggleBookmark(meta);
        }}
        title={bookmarked
          ? t('nodeLibrary.removeBookmark', { name: meta.display_name, key: favouriteKey })
          : t('nodeLibrary.bookmarkNode', { name: meta.display_name, key: favouriteKey })}
      >
        <Icon name="star" size={12} />
      </span>
      <span aria-hidden="true" className="node-search-result-action">
        <Icon name="plus" size={12} />
      </span>
      {showPreview && (
        <div className="node-preview-tooltip" role="tooltip" onMouseEnter={cancelShow}>
          <div className="node-preview-tooltip-title">{meta.display_name}</div>
          <div className="node-preview-tooltip-id">{meta.id}</div>
          {meta.description && (
            <div className="node-preview-tooltip-desc">{meta.description}</div>
          )}
          {ports.inputs.length > 0 && (
            <div className="node-preview-tooltip-section">
              <div className="node-preview-tooltip-heading">{t('nodeLibrary.inputs')}</div>
              {ports.inputs.map(port => (
                <div key={port.name} className="node-preview-tooltip-port">
                  <span className="node-preview-tooltip-port-name">{port.name}</span>
                  <span className="node-preview-tooltip-port-type">{port.type}</span>
                </div>
              ))}
            </div>
          )}
          {ports.outputs.length > 0 && (
            <div className="node-preview-tooltip-section">
              <div className="node-preview-tooltip-heading">{t('nodeLibrary.outputs')}</div>
              {ports.outputs.map(port => (
                <div key={port.name} className="node-preview-tooltip-port">
                  <span className="node-preview-tooltip-port-name">{port.name}</span>
                  <span className="node-preview-tooltip-port-type">{port.type}</span>
                </div>
              ))}
            </div>
          )}
          {tools.length > 0 && (
            <div className="node-preview-tooltip-section">
              <div className="node-preview-tooltip-heading">{t('nodeLibrary.tools')}</div>
              <div className="node-preview-tooltip-tools">{tools.join(', ')}</div>
            </div>
          )}
        </div>
      )}
    </div>
  );
});

export default function NodeLibraryPanel({ objectInfo, loading, error, onRetry, onAddNode, onAddGeneratedNode, onClose }: NodeLibraryPanelProps) {
  const { t } = useTranslation();
  const listId = useId();
  // What was typed while the panel was loading is the first query.
  const [query, setQuery] = useState(takeNodeSearchTyping);
  const typedWhileOpening = useRef(query !== '');
  useLayoutEffect(() => {
    setNodeSearchMounted(true);
    return () => setNodeSearchMounted(false);
  }, []);
  // The input follows every keystroke; the search and the list follow when
  // the browser has time, so typing never waits for a re-rank. Enter pressed
  // before they caught up renders the results of what was typed first, so it
  // never adds a node from the previous query's list.
  const deferredQuery = useDeferredValue(query);
  const [enterQuery, setEnterQuery] = useState<string | null>(null);
  const shownQuery = enterQuery === query ? query : deferredQuery;
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  // Opening the panel, or asking for node search while it is open, puts the
  // caret in the search box with any previous query selected, so typing
  // replaces it.
  const focusRequest = useAtomValue(nodeSearchFocusAtom);
  const [showAtlas, setShowAtlas] = useState(false);
  const [showRegistry, setShowRegistry] = useState(false);
  useEffect(() => {
    if (showRegistry) return;
    const input = searchInputRef.current;
    if (!input) return;
    input.focus({ preventScroll: true });
    // Typing that opened the panel goes on; it is not replaced by the next key.
    if (typedWhileOpening.current) {
      typedWhileOpening.current = false;
      input.setSelectionRange(input.value.length, input.value.length);
    } else {
      input.select();
    }
  }, [focusRequest, showRegistry]);

  const [tab, setTab] = useState<LibraryTab>('all');
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(DEFAULT_OPEN_NODE_CATEGORIES);
  // "Show all" applies to the query it was clicked for.
  const [showAllFor, setShowAllFor] = useState<string | null>(null);

  // The "Browse more" menu and the registry size it shows, fetched the first
  // time the menu opens.
  const browseButtonRef = useRef<HTMLButtonElement | null>(null);
  const browseMenuRef = useRef<HTMLDivElement | null>(null);
  const [browseMenu, setBrowseMenu] = useState<{ x: number; y: number } | null>(null);
  const browseMenuWasOpen = useRef(false);
  const [registryRequested, setRegistryRequested] = useState(false);
  const [registryTotal, setRegistryTotal] = useState<number | null>(null);
  useEffect(() => {
    if (!registryRequested) return;
    const controller = new AbortController();
    apiGet<{ schema_version: number; total: number }>('/registry/nodes?offset=0&limit=1', { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted && data.schema_version === 1 && Number.isFinite(data.total)) setRegistryTotal(data.total);
      })
      .catch(() => { /* The registry panel owns its retry and error state. */ });
    return () => controller.abort();
  }, [registryRequested]);
  useEffect(() => {
    if (browseMenu) browseMenuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [browseMenu]);

  // Active category filters: chips above the list that narrow every list to
  // those categories. The filter button on a category header toggles one.
  const [categoryFilters, setCategoryFilters] = useState<Set<string>>(new Set());
  const toggleCategoryFilter = (label: string) => {
    setCategoryFilters(prev => {
      const next = new Set(prev);
      next.has(label) ? next.delete(label) : next.add(label);
      return next;
    });
  };
  const clearCategoryFilters = () => setCategoryFilters(new Set());
  const inFilter = useCallback(
    (meta: NodeMetadata) => categoryFilters.size === 0 || categoryFilters.has(canonicalNodeCategory(meta.category)),
    [categoryFilters],
  );

  const { recentNodes, rememberNode, clearRecentNodes } = useRecentNodes(objectInfo, { limit: RECENT_LIMIT });
  const { usageCounts, recordNodeUsage, clearUsageStats } = useNodeUsageStats(objectInfo);
  const searchResults = useNodeSearch(objectInfo, shownQuery, { usage: usageCounts });

  // Bookmarked node types, read once per change of the bookmark store (here,
  // from another panel, or another tab) and handed to every row.
  const [bookmarkedIds, setBookmarkedIds] = useState(bookmarkedNodeIds);
  useEffect(() => subscribeNodeBookmarks(() => setBookmarkedIds(bookmarkedNodeIds())), []);

  const hasQuery = shownQuery.trim().length > 0;
  const totalNodes = Object.values(objectInfo).length;
  const matchedResults = useMemo(
    () => (hasQuery ? searchResults.filter(result => inFilter(result.meta)) : []),
    [hasQuery, searchResults, inFilter],
  );

  // The rows of the windowed list, and the nodes Enter and the arrow keys can
  // reach: only rows that are rendered, never a node in a collapsed category.
  const { rows, keyboardNodes, positions } = useMemo(() => {
    const flat: LibraryRow[] = [];
    const nodeRow = (meta: NodeMetadata, extra: Partial<Extract<LibraryRow, { kind: 'node' }>> = {}) => {
      flat.push({ kind: 'node', key: meta.id, meta, matches: NO_MATCHES, showCategory: true, ...extra });
    };
    if (hasQuery) {
      const shown = showAllFor === shownQuery ? matchedResults : matchedResults.slice(0, RESULT_LIMIT);
      for (const result of shown) nodeRow(result.meta, { matches: result.matches });
      if (shown.length < matchedResults.length) flat.push({ kind: 'more', key: '__more', total: matchedResults.length });
    } else if (tab === 'favourites') {
      [...bookmarkedIds]
        .map(id => objectInfo[id])
        .filter((meta): meta is NodeMetadata => Boolean(meta) && inFilter(meta))
        .sort((a, b) => a.display_name.localeCompare(b.display_name))
        .forEach(meta => nodeRow(meta));
    } else if (tab === 'recent') {
      recentNodes.filter(inFilter).forEach(meta => nodeRow(meta, { usageCount: usageCounts[meta.id] ?? 0 }));
    } else {
      // Grouped by category id, so spellings of one category share a group.
      const grouped = new Map<string, NodeMetadata[]>();
      for (const { meta } of searchResults) {
        if (!inFilter(meta)) continue;
        const category = canonicalNodeCategory(meta.category);
        const nodes = grouped.get(category);
        if (nodes) nodes.push(meta); else grouped.set(category, [meta]);
      }
      for (const category of [...grouped.keys()].sort(compareNodeCategories)) {
        const nodes = grouped.get(category)!.sort((a, b) => a.display_name.localeCompare(b.display_name));
        const open = expanded.has(category);
        flat.push({ kind: 'header', key: `header:${category}`, category, count: nodes.length, expanded: open });
        if (open) nodes.forEach(meta => nodeRow(meta, { key: `${category}:${meta.id}`, showCategory: false }));
      }
    }
    const reachable = flat.flatMap(row => (row.kind === 'node' ? [row.meta] : []));
    // Where each node row sits among the node rows (headers and "Show all"
    // are not options), as assistive technology announces it.
    const positions = new Map<string, number>();
    for (const row of flat) if (row.kind === 'node') positions.set(row.key, positions.size + 1);
    return { rows: flat, keyboardNodes: reachable, positions };
  }, [hasQuery, showAllFor, shownQuery, matchedResults, tab, bookmarkedIds, objectInfo, inFilter, recentNodes, usageCounts, searchResults, expanded]);

  // The active row belongs to the list it was chosen in: a new query or tab
  // starts again at the first row, which is what Enter adds.
  const listKey = hasQuery ? `query:${shownQuery}` : `tab:${tab}`;
  const [activeChoice, setActiveChoice] = useState<{ list: string; id: string } | null>(null);
  const keyboardIds = useMemo(() => new Set(keyboardNodes.map(node => node.id)), [keyboardNodes]);
  const activeNodeId = activeChoice && activeChoice.list === listKey && keyboardIds.has(activeChoice.id)
    ? activeChoice.id
    : keyboardNodes[0]?.id ?? null;
  const setActiveNodeId = useCallback((id: string) => setActiveChoice({ list: listKey, id }), [listKey]);

  // The row of the active node; the list scrolls to it when it changes.
  const activeRowKey = useMemo(
    () => rows.find(row => row.kind === 'node' && row.meta.id === activeNodeId)?.key,
    [rows, activeNodeId],
  );

  const toggle = (cat: string) => {
    setExpanded(prev => {
      const n = new Set(prev);
      n.has(cat) ? n.delete(cat) : n.add(cat);
      return n;
    });
  };

  const chooseNode = useCallback((meta: NodeMetadata) => {
    rememberNode(meta);
    recordNodeUsage(meta);
    onAddNode(meta);
  }, [rememberNode, recordNodeUsage, onAddNode]);
  const toggleBookmark = useCallback((meta: NodeMetadata) => { toggleNodeBookmark(meta.id); }, []);

  const moveActive = (delta: number) => {
    if (keyboardNodes.length === 0) return;
    const currentIndex = activeNodeId ? keyboardNodes.findIndex(node => node.id === activeNodeId) : -1;
    const nextIndex = currentIndex < 0
      ? 0
      : (currentIndex + delta + keyboardNodes.length) % keyboardNodes.length;
    setActiveNodeId(keyboardNodes[nextIndex].id);
  };

  // What Enter chooses from, as of the last commit: after the flushSync below
  // that is the list for the typed query.
  const committedKeyboard = useRef({ nodes: keyboardNodes, activeId: activeNodeId });
  useLayoutEffect(() => {
    committedKeyboard.current = { nodes: keyboardNodes, activeId: activeNodeId };
  });

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key === 'Enter') {
      if (shownQuery !== query) flushSync(() => setEnterQuery(query));
      const { nodes, activeId } = committedKeyboard.current;
      if (nodes.length === 0) return;
      event.preventDefault();
      chooseNode(nodes.find(node => node.id === activeId) || nodes[0]);
      return;
    }
    if (keyboardNodes.length === 0) return;

    if (isFavouriteKey(event)) {
      event.preventDefault();
      const active = keyboardNodes.find(node => node.id === activeNodeId);
      if (active) toggleBookmark(active);
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      moveActive(1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      moveActive(-1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      setActiveNodeId(keyboardNodes[0].id);
    } else if (event.key === 'End') {
      event.preventDefault();
      setActiveNodeId(keyboardNodes[keyboardNodes.length - 1].id);
    }
  };

  const handleTabKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = TABS[(TABS.indexOf(tab) + step + TABS.length) % TABS.length];
    setTab(next);
    event.currentTarget.querySelector<HTMLElement>(`[data-tab="${next}"]`)?.focus();
  };

  // A press on the button while the menu is open closes it (the menu's own
  // outside-press handler) and must not open it again on the click after.
  const toggleBrowseMenu = (event: MouseEvent<HTMLButtonElement>) => {
    const wasOpen = browseMenuWasOpen.current;
    browseMenuWasOpen.current = false;
    if (wasOpen) return;
    if (browseMenu) { setBrowseMenu(null); return; }
    const rect = event.currentTarget.getBoundingClientRect();
    setRegistryRequested(true);
    setBrowseMenu({ x: rect.left, y: rect.bottom + 4 });
  };
  const closeBrowseMenu = useCallback(() => {
    // Escape or a choice inside the menu hands focus back to its button.
    if (browseMenuRef.current?.contains(document.activeElement)) browseButtonRef.current?.focus();
    setBrowseMenu(null);
  }, []);
  const browseItems: MenuItem[] = [
    {
      key: 'atlas',
      icon: 'map',
      label: t('toolAtlas.title'),
      onClick: () => {
        // The Atlas dialog returns focus to whatever had it when it opened.
        browseButtonRef.current?.focus();
        setShowAtlas(true);
      },
    },
    {
      key: 'registry',
      icon: 'server',
      label: registryTotal === null
        ? t('nodeLibrary.registryMenuItem')
        : t('nodeLibrary.registryMenuItemCount', { count: registryTotal, total: registryTotal.toLocaleString() }),
      onClick: () => setShowRegistry(true),
    },
  ];

  if (showRegistry) return (
    <Suspense fallback={<Spinner label={t('registry.loadingMetadata')} />}>
      <BiotoolsRegistryPanel objectInfo={objectInfo} onAddNode={chooseNode} onAddGeneratedNode={async nodeId => {
        await onAddGeneratedNode(nodeId);
      }} onBack={() => setShowRegistry(false)} onClose={onClose} />
    </Suspense>
  );

  const categoryDisplayLabel = (label: string) => categoryLabel(label, t);
  const emptyText = hasQuery
    ? t('nodeLibrary.emptyQuery', { query: shownQuery })
    : tab === 'favourites'
      ? t('nodeLibrary.emptyFavourites')
      : tab === 'recent' ? t('nodeLibrary.emptyRecent') : null;

  return (
    <div className="rail-panel node-library-panel">
      {showAtlas && <Suspense fallback={<Spinner label={t('toolAtlas.loading')} />}>
        <ToolAtlas objectInfo={objectInfo} onAddNode={chooseNode} onClose={() => setShowAtlas(false)} />
      </Suspense>}
      <div className="rail-panel-header">
        <span>{t('nodeLibrary.title')}</span>
        <button className="btn btn-icon btn-sm" onClick={onClose} title={t('nodeLibrary.closeTitle')}>
          <Icon name="close" size={14} />
        </button>
      </div>
      <div className="rail-panel-body">
        <div className="node-library-searchbar">
          <div className="node-search-wrap">
            <input
              ref={searchInputRef}
              className="palette-search node-search-input"
              placeholder={t('nodeLibrary.searchPlaceholder')}
              value={query}
              onChange={e => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              aria-activedescendant={activeRowKey && activeNodeId ? safeNodeDomId('node-library-result', activeNodeId) : undefined}
              aria-label={t('nodeLibrary.searchAria')}
              aria-describedby={`${listId}-hint`}
              aria-controls={listId}
              aria-autocomplete="list"
              role="combobox"
              aria-expanded="true"
            />
            <span className="node-search-icon"><Icon name="search" size={14} /></span>
            <span id={`${listId}-hint`} hidden>
              {t('nodeLibrary.keyboardHint', { key: favouriteKeyLabel() })}
            </span>
          </div>
          <button
            ref={browseButtonRef}
            type="button"
            className="btn btn-sm node-library-browse"
            aria-haspopup="menu"
            aria-expanded={browseMenu !== null}
            onPointerDown={() => { browseMenuWasOpen.current = browseMenu !== null; }}
            onClick={toggleBrowseMenu}
          >
            {t('nodeLibrary.browseMore')}
            <Icon name="chevronDown" size={12} />
          </button>
        </div>
        {browseMenu && createPortal(
          // The panel contains its layout (container queries), which would
          // trap the fixed-position menu inside it; the menu lives in the body.
          <div ref={browseMenuRef} className="node-library-browse-menu">
            <ContextMenu x={browseMenu.x} y={browseMenu.y} items={browseItems} onClose={closeBrowseMenu} />
          </div>,
          document.body,
        )}
        {error && (
          <div role="alert" style={{ marginBottom: 8, overflowWrap: 'anywhere' }}>
            <p>{error}</p>
            {onRetry && <button type="button" className="btn btn-sm" onClick={onRetry} disabled={loading}>
              {t('objectInfo.retry')}
            </button>}
          </div>
        )}
        {hasQuery ? (
          <div className="node-search-summary">
            <span>
              {t('nodeLibrary.matchCount', { count: matchedResults.length })}
              {categoryFilters.size ? ` ${t('nodeLibrary.filteredSuffix')}` : ''}
            </span>
          </div>
        ) : (
          <div className="node-library-tabs" role="tablist" aria-label={t('nodeLibrary.tabsAria')} onKeyDown={handleTabKeyDown}>
            {TABS.map(name => (
              <button
                key={name}
                type="button"
                role="tab"
                data-tab={name}
                aria-selected={tab === name}
                aria-controls={listId}
                tabIndex={tab === name ? 0 : -1}
                className={`node-library-tab${tab === name ? ' is-active' : ''}`}
                onClick={() => setTab(name)}
              >
                {t(TAB_LABEL_KEYS[name])}
              </button>
            ))}
          </div>
        )}
        {!hasQuery && tab === 'recent' && recentNodes.length > 0 && (
          <div className="node-library-tab-actions">
            <button className="node-search-clear" type="button" onClick={clearRecentNodes} title={t('nodeLibrary.clearRecentNodes')}>
              {t('nodeLibrary.clearRecent')}
            </button>
            <button className="node-search-clear" type="button" onClick={clearUsageStats} title={t('nodeLibrary.resetUsageFrequency')}>
              {t('nodeLibrary.resetCounts')}
            </button>
          </div>
        )}
        {categoryFilters.size > 0 && (
          <div className="node-filter-chips" role="group" aria-label={t('nodeLibrary.activeCategoryFilters')}>
            {Array.from(categoryFilters).map(label => (
              <button
                key={label}
                type="button"
                className="node-filter-chip"
                onClick={() => toggleCategoryFilter(label)}
                title={t('nodeLibrary.removeFilterTitle', { label: categoryDisplayLabel(label) })}
              >
                <span>{categoryDisplayLabel(label)}</span>
                <Icon name="close" size={10} />
              </button>
            ))}
            {categoryFilters.size > 1 && (
              <button
                type="button"
                className="node-filter-chip-clear"
                onClick={clearCategoryFilters}
                title={t('nodeLibrary.clearAllFilters')}
              >
                {t('nodeLibrary.clearAll')}
              </button>
            )}
          </div>
        )}
        {loading && totalNodes === 0 && (
          <div className="node-search-group" style={{ padding: '8px 12px' }}>
            <SkeletonList count={6} rowHeight={18} widths={['65%', '90%', '40%', '75%', '85%', '55%']} />
          </div>
        )}
        {rows.length > 0 ? (
        <VirtualList
          className="node-search-results node-library-results"
          // Still showing the previous query's results.
          aria-busy={shownQuery !== query}
          // The listbox holds the node rows only; the category headers and
          // "Show all" sit beside it, in their places on screen.
          listProps={{ id: listId, role: 'listbox', 'aria-label': t('nodeLibrary.resultsAria') }}
          inList={isNodeRow}
          items={rows}
          rowHeight={rowHeight}
          rowKey={rowKey}
          scrollToKey={activeRowKey}
          // The row the search box names as active stays in the DOM when the
          // list is scrolled away from it.
          keepMountedKey={activeRowKey}
          rowClassName={row => row.kind === 'header' ? 'node-library-row-header' : 'node-library-row'}
          renderRow={row => {
            if (row.kind === 'node') {
              return (
                <NodeLibraryResult
                  meta={row.meta}
                  matches={row.matches}
                  active={activeNodeId === row.meta.id}
                  position={positions.get(row.key) ?? 0}
                  setSize={keyboardNodes.length}
                  showCategory={row.showCategory}
                  usageCount={row.usageCount}
                  bookmarked={bookmarkedIds.has(row.meta.id)}
                  onChoose={chooseNode}
                  onFocus={setActiveNodeId}
                  onToggleBookmark={toggleBookmark}
                />
              );
            }
            if (row.kind === 'more') {
              return (
                <button type="button" className="node-library-show-all" onClick={() => setShowAllFor(shownQuery)}>
                  {t('nodeLibrary.showAll', { count: row.total })}
                </button>
              );
            }
            const groupLabel = categoryDisplayLabel(row.category);
            const filtered = categoryFilters.has(row.category);
            return (
              <div className="node-category-row">
                <button
                  type="button"
                  className="node-category-toggle"
                  aria-expanded={row.expanded}
                  onClick={() => toggle(row.category)}
                  title={row.expanded
                    ? t('nodeLibrary.collapseGroup', { label: groupLabel })
                    : t('nodeLibrary.expandGroup', { label: groupLabel })}
                >
                  <Icon name={row.expanded ? 'chevronDown' : 'chevronRight'} size={12} />
                  <span>{groupLabel}</span>
                  <span className="node-category-count">{row.count}</span>
                </button>
                <button
                  type="button"
                  className={`node-category-filter ${filtered ? 'is-active' : ''}`}
                  onClick={() => toggleCategoryFilter(row.category)}
                  title={filtered
                    ? t('nodeLibrary.removeCategoryFilter', { label: groupLabel })
                    : t('nodeLibrary.filterTo', { label: groupLabel })}
                  aria-pressed={filtered}
                >
                  <Icon name={filtered ? 'check' : 'plus'} size={10} />
                </button>
              </div>
            );
          }}
        />
        ) : emptyText !== null && !(loading && totalNodes === 0) ? (
          <div className="node-search-empty">{emptyText}</div>
        ) : null}
        <div className="node-library-footer">
          {loading && totalNodes === 0 ? (
            <span className="node-library-footer-loading">
              <Spinner size="sm" label={t('nodeLibrary.loadingNodes')} /> {t('nodeLibrary.loadingRegistry')}
            </span>
          ) : t('nodeLibrary.nodesAvailable', { count: totalNodes })}
        </div>
      </div>
    </div>
  );
}

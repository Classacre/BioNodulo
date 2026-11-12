import { lazy, memo, Suspense, useCallback, useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import type { KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useAtomValue } from 'jotai';
import type { ObjectInfo, NodeMetadata } from '../../types';
import { apiGet } from '../../api/client';
import {
  DEFAULT_OPEN_NODE_CATEGORIES, canonicalNodeCategory, compareNodeCategories, nodeCategoryDisplayLabel,
} from '../../utils/nodeCategories';
import { useNodeSearch, useRecentNodes, useNodeUsageStats } from '../../utils/nodeSearch';
import { bookmarkedNodeIds, subscribeNodeBookmarks, toggleNodeBookmark } from '../../state/nodeBookmarks';
import Icon from '../ui/Icon';
import VirtualList from '../ui/VirtualList';
import { SkeletonList } from '../ui/Skeleton';
import { Spinner } from '../ui';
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

interface NodeGroup {
  label: string;
  nodes: NodeMetadata[];
  recent?: boolean;
  frequent?: boolean;
  bookmarked?: boolean;
}

function safeNodeDomId(scope: string, id: string): string {
  return `${scope}-${id.replace(/[^a-zA-Z0-9_-]/g, '-')}`;
}

function uniqueNodes(nodes: NodeMetadata[]): NodeMetadata[] {
  const seen = new Set<string>();
  return nodes.filter(node => {
    if (seen.has(node.id)) return false;
    seen.add(node.id);
    return true;
  });
}

function buildGroups(
  searchResults: NodeMetadata[],
  recentNodes: NodeMetadata[],
  frequentNodes: NodeMetadata[],
  bookmarkedNodes: NodeMetadata[],
  showHeuristicGroups: boolean,
  ranked: boolean,
  labels: { bookmarks: string; mostUsed: string; recentlyUsed: string },
): NodeGroup[] {
  const groups: NodeGroup[] = [];
  // Bookmarks sit at the top regardless of search/category state — they're an
  // explicit user signal and should win over both frequency and recency.
  if (showHeuristicGroups && bookmarkedNodes.length > 0) {
    groups.push({ label: labels.bookmarks, nodes: bookmarkedNodes, bookmarked: true });
  }
  const bookmarkedIds = new Set(bookmarkedNodes.map(meta => meta.id));
  if (showHeuristicGroups && frequentNodes.length > 0) {
    const filteredFrequent = frequentNodes.filter(meta => !bookmarkedIds.has(meta.id));
    if (filteredFrequent.length > 0) {
      groups.push({ label: labels.mostUsed, nodes: filteredFrequent, frequent: true });
    }
  }
  if (showHeuristicGroups && recentNodes.length > 0) {
    // De-duplicate against bookmarks + frequent so the same node isn't shown
    // multiple times in the top section.
    const seen = new Set<string>(bookmarkedIds);
    frequentNodes.forEach(meta => seen.add(meta.id));
    const filteredRecent = recentNodes.filter(meta => !seen.has(meta.id));
    if (filteredRecent.length > 0) {
      groups.push({ label: labels.recentlyUsed, nodes: filteredRecent, recent: true });
    }
  }

  // Grouped by category id, so spellings of one category share a group. With
  // a query the group of the best match comes first; without one, table order.
  const grouped = new Map<string, NodeMetadata[]>();
  for (const meta of searchResults) {
    const category = canonicalNodeCategory(meta.category);
    const nodes = grouped.get(category);
    if (nodes) nodes.push(meta); else grouped.set(category, [meta]);
  }
  const categories = [...grouped.keys()];
  if (!ranked) categories.sort(compareNodeCategories);
  for (const label of categories) {
    groups.push({ label, nodes: grouped.get(label)!.sort((a, b) => a.display_name.localeCompare(b.display_name)) });
  }
  return groups;
}

// Fixed row heights for the windowed list (see .node-library-row in
// index.css): a group header with the gap above it, and a node row with the
// gap below it.
const HEADER_ROW_HEIGHT = 33;
const NODE_ROW_HEIGHT = 82;

type LibraryRow =
  | { kind: 'header'; key: string; group: NodeGroup; expanded: boolean }
  | { kind: 'node'; key: string; group: NodeGroup; meta: NodeMetadata; groupEnd: boolean };

const rowHeight = (row: LibraryRow) => row.kind === 'header' ? HEADER_ROW_HEIGHT : NODE_ROW_HEIGHT;
const rowKey = (row: LibraryRow) => row.key;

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
  active,
  recent,
  usageCount,
  bookmarked,
  onChoose,
  onFocus,
  onToggleBookmark,
}: {
  meta: NodeMetadata;
  active: boolean;
  recent?: boolean;
  usageCount?: number;
  bookmarked?: boolean;
  onChoose: (meta: NodeMetadata) => void;
  onFocus: (id: string) => void;
  onToggleBookmark: (meta: NodeMetadata) => void;
}) {
  const { t } = useTranslation();
  const tools = meta.requires_external_tools || [];
  const subtitle = meta.description || meta.id;
  const categoryLabel = nodeCategoryDisplayLabel(meta.category, t, t('nodeLibrary.otherCategory'));
  const [showPreview, setShowPreview] = useState(false);
  const hoverTimer = useRef<number | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);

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

  return (
    <button
      ref={buttonRef}
      id={safeNodeDomId('node-library-result', meta.id)}
      type="button"
      className={`node-search-result node-library-result ${active ? 'is-active' : ''} ${recent ? 'is-recent' : ''}`}
      onClick={() => onChoose(meta)}
      onMouseEnter={() => { onFocus(meta.id); scheduleShow(); }}
      onMouseLeave={cancelShow}
      onFocus={() => onFocus(meta.id)}
      onBlur={cancelShow}
      title={usageCount
        ? t('nodeLibrary.addNodeUsedTitle', { name: meta.display_name, count: usageCount })
        : t('nodeLibrary.addNodeTitle', { name: meta.display_name })}
    >
      <span className="node-search-result-main">
        <span className="node-search-result-title">
          {meta.display_name}
          {usageCount !== undefined && usageCount > 0 && (
            <span className="node-usage-badge" aria-label={t('nodeLibrary.usedTimes', { count: usageCount })}>
              {usageCount}×
            </span>
          )}
        </span>
        <span className="node-search-result-desc">{subtitle}</span>
        <span className="node-search-result-meta">
          {categoryLabel}
          {tools.length > 0 && ` - ${tools.slice(0, 2).join(', ')}`}
        </span>
      </span>
      <span
        className={`node-bookmark-toggle ${bookmarked ? 'is-on' : ''}`}
        role="button"
        tabIndex={-1}
        aria-label={bookmarked
          ? t('nodeLibrary.removeBookmark', { name: meta.display_name })
          : t('nodeLibrary.bookmarkNode', { name: meta.display_name })}
        onClick={event => { event.stopPropagation(); onToggleBookmark(meta); }}
        title={bookmarked ? t('nodeLibrary.bookmarkedTitle') : t('nodeLibrary.bookmarkTitle')}
      >
        <Icon name="star" size={12} />
      </span>
      <span className="node-search-result-action" aria-hidden="true">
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
    </button>
  );
});

export default function NodeLibraryPanel({ objectInfo, loading, error, onRetry, onAddNode, onAddGeneratedNode, onClose }: NodeLibraryPanelProps) {
  const { t } = useTranslation();
  const [query, setQuery] = useState('');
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
    input.select();
  }, [focusRequest, showRegistry]);
  const [registryTotal, setRegistryTotal] = useState<number | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    apiGet<{ schema_version: number; total: number }>('/registry/nodes?offset=0&limit=1', { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted && data.schema_version === 1 && Number.isFinite(data.total)) setRegistryTotal(data.total);
      })
      .catch(() => { /* The registry panel owns its retry and error state. */ });
    return () => controller.abort();
  }, []);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(DEFAULT_OPEN_NODE_CATEGORIES);
  const [activeNodeId, setActiveNodeId] = useState<string | null>(null);

  // Active category filters: chips above the search input that narrow the
  // result list to those categories. Clicking a category header toggles it.
  const [categoryFilters, setCategoryFilters] = useState<Set<string>>(new Set());
  const toggleCategoryFilter = (label: string) => {
    setCategoryFilters(prev => {
      const next = new Set(prev);
      next.has(label) ? next.delete(label) : next.add(label);
      return next;
    });
  };
  const clearCategoryFilters = () => setCategoryFilters(new Set());

  const searchResults = useNodeSearch(objectInfo, shownQuery);
  const { recentNodes, rememberNode, clearRecentNodes } = useRecentNodes(objectInfo);
  const { frequentNodes, recordNodeUsage, getNodeUsageCount, clearUsageStats } = useNodeUsageStats(objectInfo);
  const frequentMetas = useMemo(() => frequentNodes.map(entry => entry.meta), [frequentNodes]);

  // Bookmarked node types, read once per change of the bookmark store (here,
  // from another panel, or another tab) and handed to every row.
  const [bookmarkedIds, setBookmarkedIds] = useState(bookmarkedNodeIds);
  useEffect(() => subscribeNodeBookmarks(() => setBookmarkedIds(bookmarkedNodeIds())), []);
  const bookmarkedMetas = useMemo(
    () => [...bookmarkedIds].sort().map(id => objectInfo[id]).filter((meta): meta is NodeMetadata => Boolean(meta)),
    [objectInfo, bookmarkedIds],
  );

  const searchedNodes = useMemo(() => {
    const all = searchResults.map(result => result.meta);
    if (categoryFilters.size === 0) return all;
    return all.filter(meta => categoryFilters.has(canonicalNodeCategory(meta.category)));
  }, [searchResults, categoryFilters]);
  const categoryDisplayLabel = (label: string) => nodeCategoryDisplayLabel(label, t, t('nodeLibrary.otherCategory'));
  const hasQuery = shownQuery.trim().length > 0;
  const groups = useMemo(
    () => buildGroups(
      searchedNodes,
      recentNodes,
      frequentMetas,
      bookmarkedMetas,
      !hasQuery && categoryFilters.size === 0,
      hasQuery,
      {
        bookmarks: t('nodeLibrary.bookmarks'),
        mostUsed: t('nodeLibrary.mostUsed'),
        recentlyUsed: t('nodeLibrary.recentlyUsed'),
      },
    ),
    [hasQuery, recentNodes, frequentMetas, bookmarkedMetas, searchedNodes, categoryFilters, t],
  );
  const keyboardNodes = useMemo(() => uniqueNodes(groups.flatMap(group => group.nodes)), [groups]);
  const totalNodes = Object.values(objectInfo).length;

  useEffect(() => {
    if (keyboardNodes.length === 0) {
      setActiveNodeId(null);
      return;
    }
    setActiveNodeId(prev => (prev && keyboardNodes.some(node => node.id === prev) ? prev : keyboardNodes[0].id));
  }, [keyboardNodes]);

  // Headers and node rows in one flat list for the windowed renderer.
  const rows = useMemo(() => {
    const flat: LibraryRow[] = [];
    for (const group of groups) {
      const sectionKey = group.frequent ? '__frequent' : group.recent ? '__recent' : group.label;
      const expandedGroup = Boolean(group.recent || group.frequent) || hasQuery || expanded.has(group.label);
      flat.push({ kind: 'header', key: `header:${sectionKey}`, group, expanded: expandedGroup });
      if (!expandedGroup) continue;
      group.nodes.forEach((meta, index) => flat.push({
        kind: 'node', key: `${sectionKey}-${meta.id}`, group, meta, groupEnd: index === group.nodes.length - 1,
      }));
    }
    return flat;
  }, [groups, hasQuery, expanded]);
  // The first row of the active node; the list scrolls to it when the active
  // node changes, as scrollIntoView did before the list was windowed.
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
      // A stale active node that is not in the new list falls back to the
      // first, as the active-node reset after a list change does.
      chooseNode(nodes.find(node => node.id === activeId) || nodes[0]);
      return;
    }
    if (keyboardNodes.length === 0) return;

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

  if (showRegistry) return (
    <Suspense fallback={<Spinner label={t('registry.loadingMetadata')} />}>
      <BiotoolsRegistryPanel objectInfo={objectInfo} onAddNode={chooseNode} onAddGeneratedNode={async nodeId => {
        await onAddGeneratedNode(nodeId);
      }} onBack={() => setShowRegistry(false)} onClose={onClose} />
    </Suspense>
  );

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
        {error && (
          <div role="alert" style={{ marginBottom: 8, overflowWrap: 'anywhere' }}>
            <p>{error}</p>
            {onRetry && <button type="button" className="btn btn-sm" onClick={onRetry} disabled={loading}>
              {t('objectInfo.retry')}
            </button>}
          </div>
        )}
        <button type="button" className="btn btn-sm" style={{ marginBottom: 8, marginRight: 6 }} onClick={() => setShowAtlas(true)}>
          {t('toolAtlas.open')}
        </button>
        <button type="button" className="btn btn-sm" style={{ marginBottom: 8 }} onClick={() => setShowRegistry(true)}>
          {t('registry.browse')}{registryTotal !== null ? ` · ${registryTotal.toLocaleString()} ${t('registry.referenceDefinitions')}` : ''}
        </button>
        <div className="node-search-wrap">
          <input
            ref={searchInputRef}
            className="palette-search node-search-input"
            placeholder={t('nodeLibrary.searchPlaceholder')}
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            aria-activedescendant={activeNodeId ? safeNodeDomId('node-library-result', activeNodeId) : undefined}
            aria-label={t('nodeLibrary.searchAria')}
            role="combobox"
            aria-expanded="true"
          />
          <span className="node-search-icon"><Icon name="search" size={14} /></span>
        </div>
        <div className="node-search-summary">
          <span>
            {loading && totalNodes === 0 ? (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Spinner size="sm" label={t('nodeLibrary.loadingNodes')} /> {t('nodeLibrary.loadingRegistry')}
              </span>
            ) : hasQuery
              ? `${t('nodeLibrary.matchCount', { count: searchedNodes.length })}${categoryFilters.size ? ` ${t('nodeLibrary.filteredSuffix')}` : ''}`
              : <>{t('nodeLibrary.nodesAvailable', { count: totalNodes })}{registryTotal !== null && ` · ${registryTotal.toLocaleString()} ${t('registry.biotoolsReferenceDefinitions')}`}</>}
          </span>
          {!hasQuery && recentNodes.length > 0 && (
            <button className="node-search-clear" type="button" onClick={clearRecentNodes} title={t('nodeLibrary.clearRecentNodes')}>
              {t('nodeLibrary.clearRecent')}
            </button>
          )}
        </div>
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
          items={rows}
          rowHeight={rowHeight}
          rowKey={rowKey}
          scrollToKey={activeRowKey}
          rowClassName={row => row.kind === 'header'
            ? 'node-library-row-header'
            : `node-library-row${row.groupEnd && row.group.recent ? ' is-recent-end' : ''}`}
          renderRow={row => {
            if (row.kind === 'node') {
              return (
                <NodeLibraryResult
                  meta={row.meta}
                  active={activeNodeId === row.meta.id}
                  recent={row.group.recent}
                  usageCount={row.group.frequent ? getNodeUsageCount(row.meta.id) : undefined}
                  bookmarked={bookmarkedIds.has(row.meta.id)}
                  onChoose={chooseNode}
                  onFocus={setActiveNodeId}
                  onToggleBookmark={toggleBookmark}
                />
              );
            }
            const { group, expanded: expandedGroup } = row;
            const groupLabel = categoryDisplayLabel(group.label);
            if (group.recent || group.frequent) {
              return (
                <div className={`node-search-group-label ${group.frequent ? 'is-frequent' : ''}`}>
                  <Icon name={group.frequent ? 'star' : 'clock'} size={12} />
                  <span>{groupLabel}</span>
                  {group.frequent && (
                    <button
                      type="button"
                      className="node-search-clear"
                      onClick={clearUsageStats}
                      title={t('nodeLibrary.resetUsageFrequency')}
                      style={{ marginLeft: 'auto' }}
                    >
                      {t('nodeLibrary.reset')}
                    </button>
                  )}
                </div>
              );
            }
            return (
              <div className="node-category-row">
                <button
                  type="button"
                  className="node-category-toggle"
                  onClick={() => toggle(group.label)}
                  title={expandedGroup
                    ? t('nodeLibrary.collapseGroup', { label: groupLabel })
                    : t('nodeLibrary.expandGroup', { label: groupLabel })}
                >
                  <Icon name={expandedGroup ? 'chevronDown' : 'chevronRight'} size={12} />
                  <span>{groupLabel}</span>
                  <span className="node-category-count">{group.nodes.length}</span>
                </button>
                <button
                  type="button"
                  className={`node-category-filter ${categoryFilters.has(group.label) ? 'is-active' : ''}`}
                  onClick={(event) => { event.stopPropagation(); toggleCategoryFilter(group.label); }}
                  title={categoryFilters.has(group.label)
                    ? t('nodeLibrary.removeCategoryFilter', { label: groupLabel })
                    : t('nodeLibrary.filterTo', { label: groupLabel })}
                  aria-pressed={categoryFilters.has(group.label)}
                >
                  <Icon name={categoryFilters.has(group.label) ? 'check' : 'plus'} size={10} />
                </button>
              </div>
            );
          }}
        />
        ) : (
          <div className="node-search-empty">
            {t('nodeLibrary.emptyQuery', { query: shownQuery })}
          </div>
        )}
      </div>
    </div>
  );
}

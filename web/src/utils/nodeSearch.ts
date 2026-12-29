import { useCallback, useEffect, useMemo, useState } from 'react';
import type { NodeMetadata, ObjectInfo } from '../types';
import { useFuzzyMatcher } from '../features/nodeSearch/fuzzyMatcher';
import { getNodeIndex } from '../features/nodeSearch/nodeIndex';
import { searchNodes, type NodeMatch, type SearchNodesOptions } from '../features/nodeSearch/searchNodes';

const DEFAULT_RECENT_NODE_KEY = 'bionodulo.recentNodes';
const DEFAULT_USAGE_STATS_KEY = 'bionodulo.nodeUsageStats';

interface RecentNodeOptions {
  limit?: number;
  storageKey?: string;
}

function readRecentNodeIds(storageKey: string, limit: number): string[] {
  if (typeof window === 'undefined') return [];
  try {
    const raw = window.localStorage.getItem(storageKey);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed)
      ? parsed.filter((id): id is string => typeof id === 'string').slice(0, limit)
      : [];
  } catch {
    return [];
  }
}

function persistRecentNodeIds(storageKey: string, ids: string[]): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(ids));
  } catch {
    // Recent nodes are a convenience only; storage failures should not block node insertion.
  }
}

/** Ranked matches for `query` (every node, in catalogue order, when it is empty); typo matches join them when the matcher arrives. */
export function useNodeSearch(objectInfo: ObjectInfo, query: string, options: SearchNodesOptions = {}): NodeMatch[] {
  const { accepts, produces, limit, usage } = options;
  const hasQuery = query.trim() !== '';
  const typos = useFuzzyMatcher(hasQuery) === 'ready' && hasQuery;
  return useMemo(
    () => searchNodes(getNodeIndex(objectInfo), query, { accepts, produces, limit, usage }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- searched again once the typo matcher has arrived
    [objectInfo, query, accepts, produces, limit, usage, typos],
  );
}

export function useRecentNodes(
  objectInfo: ObjectInfo,
  { limit = 6, storageKey = DEFAULT_RECENT_NODE_KEY }: RecentNodeOptions = {},
) {
  const [recentIds, setRecentIds] = useState<string[]>(() => readRecentNodeIds(storageKey, limit));
  const availableIds = useMemo(() => new Set(Object.keys(objectInfo)), [objectInfo]);

  // Drop nodes that left the registry. An empty registry means it has not
  // loaded (or failed to): pruning against it would wipe the whole history.
  useEffect(() => {
    if (availableIds.size === 0) return;
    setRecentIds(prev => {
      const next = prev.filter(id => availableIds.has(id)).slice(0, limit);
      if (next.length === prev.length && next.every((id, idx) => id === prev[idx])) return prev;
      persistRecentNodeIds(storageKey, next);
      return next;
    });
  }, [availableIds, limit, storageKey]);

  const recentNodes = useMemo(
    () => recentIds.map(id => objectInfo[id]).filter((meta): meta is NodeMetadata => Boolean(meta)),
    [objectInfo, recentIds],
  );

  // Stored at once, not from a state update: the panel that adds the node may
  // close in the same update ("Close library after add"), and an update of a
  // component that is gone never runs.
  const rememberNode = useCallback((meta: NodeMetadata) => {
    const next = [meta.id, ...readRecentNodeIds(storageKey, limit).filter(id => id !== meta.id)].slice(0, limit);
    persistRecentNodeIds(storageKey, next);
    setRecentIds(next);
  }, [limit, storageKey]);

  const clearRecentNodes = useCallback(() => {
    persistRecentNodeIds(storageKey, []);
    setRecentIds([]);
  }, [storageKey]);

  return { recentNodes, rememberNode, clearRecentNodes };
}

// ---------------------------------------------------------------------------
// Node usage frequency tracking
//
// Counts how often each node type has been added. Distinct from "recent",
// which is strictly insertion-ordered; the counts break ties in node search
// and are shown next to recently used nodes.
// ---------------------------------------------------------------------------

interface NodeUsageStatsRecord {
  count: number;
  lastUsedAt: number;
}

type StoredStats = Record<string, NodeUsageStatsRecord>;

interface UsageStatsOptions {
  storageKey?: string;
}

function readUsageStats(storageKey: string): StoredStats {
  if (typeof window === 'undefined') return {};
  try {
    const raw = window.localStorage.getItem(storageKey);
    const parsed = raw ? JSON.parse(raw) : {};
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const result: StoredStats = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (typeof key !== 'string') continue;
      const record = value as Partial<NodeUsageStatsRecord> | null;
      if (!record || typeof record !== 'object') continue;
      const count = typeof record.count === 'number' && record.count > 0 ? Math.floor(record.count) : 0;
      const lastUsedAt = typeof record.lastUsedAt === 'number' ? record.lastUsedAt : 0;
      if (count > 0) result[key] = { count, lastUsedAt };
    }
    return result;
  } catch {
    return {};
  }
}

function persistUsageStats(storageKey: string, stats: StoredStats): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(stats));
  } catch {
    // Usage stats are decoration only; failing to persist is non-fatal.
  }
}

function usageCountsOf(stats: StoredStats): Record<string, number> {
  return Object.fromEntries(Object.entries(stats).map(([id, record]) => [id, record.count]));
}

/** How often each node type was added, as stored; for search outside the Nodes panel. */
export function readNodeUsageCounts(storageKey = DEFAULT_USAGE_STATS_KEY): Record<string, number> {
  return usageCountsOf(readUsageStats(storageKey));
}

export function useNodeUsageStats(
  objectInfo: ObjectInfo,
  { storageKey = DEFAULT_USAGE_STATS_KEY }: UsageStatsOptions = {},
) {
  const [stats, setStats] = useState<StoredStats>(() => readUsageStats(storageKey));

  // Prune entries for nodes that no longer exist in the registry, once it has
  // loaded; see useRecentNodes.
  useEffect(() => {
    if (Object.keys(objectInfo).length === 0) return;
    setStats(prev => {
      let changed = false;
      const next: StoredStats = {};
      for (const [id, record] of Object.entries(prev)) {
        if (objectInfo[id]) {
          next[id] = record;
        } else {
          changed = true;
        }
      }
      if (!changed) return prev;
      persistUsageStats(storageKey, next);
      return next;
    });
  }, [objectInfo, storageKey]);

  const recordNodeUsage = useCallback((meta: NodeMetadata) => {
    setStats(prev => {
      const existing = prev[meta.id];
      const next: StoredStats = {
        ...prev,
        [meta.id]: {
          count: (existing?.count ?? 0) + 1,
          lastUsedAt: Date.now(),
        },
      };
      persistUsageStats(storageKey, next);
      return next;
    });
  }, [storageKey]);

  /** Times added, by node type id. */
  const usageCounts = useMemo(() => usageCountsOf(stats), [stats]);

  const clearUsageStats = useCallback(() => {
    persistUsageStats(storageKey, {});
    setStats({});
  }, [storageKey]);

  return { usageCounts, recordNodeUsage, clearUsageStats };
}

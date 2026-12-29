// Changes to "Recently closed" (closedTabs.ts): remembering what was closed,
// taking an entry to open it again, and removing entries. Every change reads
// the index again first. An entry's workflow is written under its own key
// before the index names it, and taken out of the index before its key is
// removed. The first change of an account also moves the single list of
// earlier versions into the index, entry by entry; what does not fit stays in
// that list, which then holds only what is left, and is tried again next time.
// Loaded on first use, with closing and with Recently closed.

import type { Workflow } from '../../types';
import { browserStorageKey, type BrowserStorageScope } from '../../utils/browserStorageScope';
import {
  CLOSED_TAB_CONTENT_KEY, CLOSED_TABS_KEY, LEGACY_CLOSED_TABS_KEY, closedTabsChanged, closedTabsState, getClosedTabs,
  isClosedTab, isClosedWorkflow, readClosedIndex, readLegacyClosedTabs, trimClosedTabs, type ClosedTab,
} from './closedTabs';

/** What the index holds of an entry: everything but the workflow. */
function indexed(entry: ClosedTab): ClosedTab {
  const { workflow: _workflow, ...rest } = entry;
  return { ...rest, viewport: rest.viewport ?? null };
}

/** Reads the index again, changes it and writes it. False when the browser refused the write. */
function changeIndex(scope: BrowserStorageScope, change: (index: ClosedTab[]) => ClosedTab[]): boolean {
  const key = browserStorageKey(CLOSED_TABS_KEY, scope);
  if (!key) return false;
  const state = closedTabsState(scope);
  const next = trimClosedTabs(change(readClosedIndex(key)).map(indexed));
  state.list = null;
  try {
    localStorage.setItem(key, JSON.stringify(next));
    state.stored = next;
    return true;
  } catch {
    state.stored = null;
    return false;
  }
}

function contentKey(scope: BrowserStorageScope, key: string): string | null {
  const base = browserStorageKey(CLOSED_TAB_CONTENT_KEY, scope);
  return base === null ? null : `${base}:${key}`;
}

function writeContent(scope: BrowserStorageScope, entry: ClosedTab): boolean {
  const key = contentKey(scope, entry.key);
  if (!key || !entry.workflow) return false;
  try {
    localStorage.setItem(key, JSON.stringify(entry.workflow));
    return true;
  } catch {
    return false;
  }
}

function readContent(scope: BrowserStorageScope, entryKey: string): Workflow | undefined {
  const key = contentKey(scope, entryKey);
  if (!key) return undefined;
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) || 'null');
    return isClosedWorkflow(parsed) ? parsed : undefined;
  } catch {
    return undefined;
  }
}

function removeContent(scope: BrowserStorageScope, entryKey: string): void {
  const key = contentKey(scope, entryKey);
  if (!key) return;
  try {
    localStorage.removeItem(key);
  } catch { /* nothing to remove */ }
}

/**
 * Stores entries; the keys of those that hold a workflow and could not be
 * stored come back. Those are kept for this page.
 */
function store(scope: BrowserStorageScope, entries: readonly ClosedTab[]): Set<string> {
  const state = closedTabsState(scope);
  const notKept = new Set<string>();
  const keep = (entry: ClosedTab) => {
    state.memory = [...state.memory.filter(item => item.key !== entry.key), entry];
    if (entry.content) notKept.add(entry.key);
  };
  if (!browserStorageKey(CLOSED_TABS_KEY, scope)) {
    for (const entry of entries) keep(entry);
    return notKept;
  }
  const indexing: ClosedTab[] = [];
  for (const entry of entries) {
    if (entry.content && !writeContent(scope, entry)) keep(entry);
    else indexing.push(entry);
  }
  if (indexing.length === 0) return notKept;
  const keys = new Set(indexing.map(entry => entry.key));
  if (!changeIndex(scope, index => [...indexing, ...index.filter(entry => !keys.has(entry.key))])) {
    for (const entry of indexing) {
      if (entry.content) removeContent(scope, entry.key);
      keep(entry);
    }
  }
  return notKept;
}

/** Rewrites the list of earlier versions without these entries, or removes it when nothing is left. */
function dropLegacy(scope: BrowserStorageScope, keys: ReadonlySet<string>): void {
  const key = browserStorageKey(LEGACY_CLOSED_TABS_KEY, scope);
  if (!key || keys.size === 0) return;
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return;
    const parsed: unknown = JSON.parse(raw);
    const remaining = (Array.isArray(parsed) ? parsed : []).filter(entry => isClosedTab(entry) && !keys.has(entry.key));
    if (remaining.length) localStorage.setItem(key, JSON.stringify(remaining));
    else localStorage.removeItem(key);
  } catch { /* left as it is: what moved is known by its key next time */ }
}

/** Moves the entries of the list of earlier versions into the index; those that do not fit stay listed from there. */
function moveLegacy(scope: BrowserStorageScope): void {
  const state = closedTabsState(scope);
  const legacy = state.legacy ?? readLegacyClosedTabs(scope);
  if (legacy.length === 0 || !browserStorageKey(CLOSED_TABS_KEY, scope)) {
    state.legacy = legacy;
    return;
  }
  const indexing: ClosedTab[] = [];
  const left: ClosedTab[] = [];
  for (const entry of legacy) {
    if (entry.content && !writeContent(scope, entry)) left.push(entry);
    else indexing.push(entry);
  }
  const keys = new Set(indexing.map(entry => entry.key));
  if (indexing.length && !changeIndex(scope, index => [...indexing, ...index.filter(entry => !keys.has(entry.key))])) {
    for (const entry of indexing) {
      if (entry.content) removeContent(scope, entry.key);
      left.push(entry);
    }
    keys.clear();
  }
  dropLegacy(scope, keys);
  state.legacy = left;
  state.list = null;
}

/**
 * How old a stored workflow that the index does not name must be before it is
 * removed: a page that died between writing it and writing the index left
 * it, while another window may be between those two writes right now.
 */
export const ORPHAN_CONTENT_AGE_MS = 60_000;
const swept = new Set<string>();

/**
 * Removes, once per account and page, the stored workflows of entries the
 * index never came to name. An entry's key ends in the time it was closed and
 * a count (closeTabs.ts), which tells how old such a leftover is.
 */
function sweepOrphanContent(scope: BrowserStorageScope, now = Date.now()): void {
  const prefix = contentKey(scope, '');
  const indexKey = browserStorageKey(CLOSED_TABS_KEY, scope);
  if (!prefix || !indexKey || swept.has(prefix)) return;
  swept.add(prefix);
  const named = new Set(readClosedIndex(indexKey).map(entry => entry.key));
  try {
    const leftovers: string[] = [];
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index);
      if (!key?.startsWith(prefix) || named.has(key.slice(prefix.length))) continue;
      const parts = key.split(':');
      const closedAt = Number(parts[parts.length - 2]);
      if (Number.isFinite(closedAt) && now - closedAt > ORPHAN_CONTENT_AGE_MS) leftovers.push(key);
    }
    for (const key of leftovers) localStorage.removeItem(key);
  } catch { /* tried again on the next page */ }
}

/** Brings the account's list up to date before it is changed. */
function prepare(scope: BrowserStorageScope): void {
  getClosedTabs(scope);
  moveLegacy(scope);
  sweepOrphanContent(scope);
}

/**
 * Remembers tabs that were just closed. Resolves to the keys of the entries
 * that hold a workflow and could not be stored: they are kept for this page
 * only, and the person has to be asked before such a tab closes.
 */
export function rememberClosedTabs(entries: readonly ClosedTab[], scope: BrowserStorageScope): ReadonlySet<string> {
  if (entries.length === 0) return new Set();
  prepare(scope);
  const notKept = store(scope, entries);
  closedTabsState(scope).list = null;
  closedTabsChanged();
  return notKept;
}

function takeOut(keys: readonly string[], scope: BrowserStorageScope, withContent: boolean): ClosedTab[] {
  const taking = new Set(keys);
  if (taking.size === 0) return [];
  prepare(scope);
  const state = closedTabsState(scope);
  const taken = new Map<string, ClosedTab>();
  for (const entry of [...state.memory, ...(state.legacy ?? [])]) {
    if (taking.has(entry.key)) taken.set(entry.key, entry);
  }
  state.memory = state.memory.filter(entry => !taking.has(entry.key));
  if (state.legacy?.some(entry => taking.has(entry.key))) {
    state.legacy = state.legacy.filter(entry => !taking.has(entry.key));
    dropLegacy(scope, taking);
  }
  const fromIndex: ClosedTab[] = [];
  changeIndex(scope, index => index.filter(entry => {
    if (!taking.has(entry.key)) return true;
    fromIndex.push(entry);
    return false;
  }));
  for (const entry of fromIndex) {
    const workflow = entry.content && withContent ? readContent(scope, entry.key) : undefined;
    if (entry.content) removeContent(scope, entry.key);
    if (!taken.has(entry.key)) taken.set(entry.key, workflow ? { ...entry, workflow } : entry);
  }
  state.list = null;
  closedTabsChanged();
  return [...taken.values()];
}

/**
 * Takes entries off the list to open them again, with their workflows. An
 * entry that holds a workflow comes back without one only when its stored
 * copy could not be read.
 */
export function takeClosedTabs(keys: readonly string[], scope: BrowserStorageScope): ClosedTab[] {
  return takeOut(keys, scope, true);
}

/** Removes entries for good: the person asked for it, or the tabs they name did not close after all. */
export function removeClosedTabs(keys: readonly string[], scope: BrowserStorageScope): void {
  takeOut(keys, scope, false);
}

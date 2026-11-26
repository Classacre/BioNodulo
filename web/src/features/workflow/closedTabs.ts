// The workflow tabs that were closed, to get them back ("Recently closed").
// Once a local workflow is closed, its entry here is the only copy this
// browser keeps, so an entry that holds a workflow stays until the person
// removes it: no count and no age ends it. A cloud workflow is remembered by
// its row's id and opened again from the row; those references keep the
// newest 20 of the last 30 days. Untouched blank tabs are not remembered.
// Entries are kept per account, like the recent workflows.
//
// In storage an index lists the entries (name, place, camera; newest first)
// and each entry's workflow has a key of its own, so one workflow that does
// not fit cannot take the others with it. The storage event tells this page
// when another window of the editor changed the index, and every change reads
// it again first, so two windows never write over each other's entries.
// What could not be stored (storage full, or no storage for this account yet)
// is kept for this page only.
//
// This module reads the list, which the menus need from the start. Changing
// it (closedTabWrites.ts) is loaded on first use, with closing and Recently
// closed; it also moves the single list of earlier versions into the index.

import type { Workflow } from '../../types';
import { browserStorageKey, type BrowserStorageScope } from '../../utils/browserStorageScope';
import type { DocumentViewport } from './documents';

export const CLOSED_TABS_KEY = 'bionodulo.closedWorkflows.v2';
/** Followed by the scope's suffix, ":" and the entry's key: one closed workflow. */
export const CLOSED_TAB_CONTENT_KEY = 'bionodulo.closedWorkflow.v2';
/** The single list of earlier versions, moved into the index by the first change. */
export const LEGACY_CLOSED_TABS_KEY = 'bionodulo.closedWorkflows.v1';
/** References to cloud workflows: the newest this many, of the last CLOSED_ROW_MAX_AGE_MS. */
export const MAX_CLOSED_ROWS = 20;
export const CLOSED_ROW_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;

export interface ClosedTab {
  /** Tells entries apart: the same workflow can be closed twice. */
  key: string;
  /** The workflow's id when it was closed. */
  id: string;
  name: string;
  /** Its place in the tab strip. */
  index: number;
  viewport: DocumentViewport | null;
  closedAt: number;
  /** The entry holds the workflow itself; otherwise it names a cloud row, which reopening opens. */
  content: boolean;
  /** The workflow, when it is at hand: entries kept for this page, and what takeClosedTabs returns. */
  workflow?: Workflow;
}

/** What this page knows of one account's list. */
export interface ClosedTabsState {
  /** The index as last read or written; null when it has to be read again. */
  stored: ClosedTab[] | null;
  /** Entries this page could not store, with their workflows. */
  memory: ClosedTab[];
  /** Entries of the list of earlier versions not moved yet, with their workflows; null until read. */
  legacy: ClosedTab[] | null;
  /** The list as last handed out, so a reader gets the same array until it changes. */
  list: readonly ClosedTab[] | null;
}

export function isClosedWorkflow(value: unknown): value is Workflow {
  return Boolean(value) && typeof value === 'object' && Array.isArray((value as Workflow).nodes);
}

export function isClosedTab(value: unknown): value is ClosedTab {
  const entry = value as Partial<ClosedTab> | null;
  return Boolean(entry) && typeof entry!.key === 'string' && typeof entry!.id === 'string'
    && typeof entry!.name === 'string' && Number.isFinite(entry!.index) && Number.isFinite(entry!.closedAt);
}

function newestFirst(entries: readonly ClosedTab[]): ClosedTab[] {
  return [...entries].sort((a, b) => b.closedAt - a.closedAt);
}

/** Entries that hold a workflow stay; references to cloud rows keep the newest of the last 30 days. */
export function trimClosedTabs(entries: readonly ClosedTab[], now = Date.now()): ClosedTab[] {
  let rows = 0;
  return newestFirst(entries).filter(entry => {
    if (entry.content) return true;
    rows += 1;
    return rows <= MAX_CLOSED_ROWS && now - entry.closedAt <= CLOSED_ROW_MAX_AGE_MS;
  });
}

const states = new Map<string, ClosedTabsState>();
const listeners = new Set<() => void>();
let listening = false;

function scopeId(scope: BrowserStorageScope): string {
  return scope.storageSuffix === null ? `memory:${scope.identity}` : scope.storageSuffix;
}

/** This page's state of one account's list, shared with closedTabWrites.ts. */
export function closedTabsState(scope: BrowserStorageScope): ClosedTabsState {
  const id = scopeId(scope);
  let state = states.get(id);
  if (!state) {
    state = { stored: null, memory: [], legacy: null, list: null };
    states.set(id, state);
  }
  return state;
}

/** Tells the readers that a list changed. */
export function closedTabsChanged(): void {
  for (const listener of listeners) listener();
}

// Another window of the editor changed a list: read it again when asked.
function listenToOtherWindows(): void {
  if (listening || typeof window === 'undefined') return;
  listening = true;
  window.addEventListener('storage', event => {
    if (event.key !== null && !event.key.startsWith(CLOSED_TABS_KEY) && !event.key.startsWith(LEGACY_CLOSED_TABS_KEY)) return;
    for (const state of states.values()) {
      state.stored = null;
      state.legacy = null;
      state.list = null;
    }
    closedTabsChanged();
  });
}

/** The entries of the index under `key`, as stored. */
export function readClosedIndex(key: string): ClosedTab[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) || '[]');
    return Array.isArray(parsed)
      ? parsed.filter(isClosedTab).map(entry => ({ ...entry, content: entry.content === true, viewport: entry.viewport ?? null }))
      : [];
  } catch {
    return [];
  }
}

/** The entries of the list of earlier versions, with their workflows. */
export function readLegacyClosedTabs(scope: BrowserStorageScope): ClosedTab[] {
  const key = browserStorageKey(LEGACY_CLOSED_TABS_KEY, scope);
  if (!key) return [];
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) || '[]');
    return (Array.isArray(parsed) ? parsed : []).filter(isClosedTab).map(entry => {
      const { workflow, ...rest } = entry;
      const kept = isClosedWorkflow(workflow) ? workflow : undefined;
      return { ...rest, viewport: rest.viewport ?? null, content: Boolean(kept), ...(kept ? { workflow: kept } : {}) };
    });
  } catch {
    return [];
  }
}

function listFor(scope: BrowserStorageScope): readonly ClosedTab[] {
  listenToOtherWindows();
  const state = closedTabsState(scope);
  if (state.list) return state.list;
  const key = browserStorageKey(CLOSED_TABS_KEY, scope);
  if (state.stored === null) state.stored = key ? trimClosedTabs(readClosedIndex(key)) : [];
  if (state.legacy === null) state.legacy = readLegacyClosedTabs(scope);
  const seen = new Set(state.stored.map(entry => entry.key));
  const extra = [...state.memory, ...state.legacy].filter(entry => {
    if (seen.has(entry.key)) return false;
    seen.add(entry.key);
    return true;
  });
  state.list = newestFirst([...extra, ...state.stored]);
  return state.list;
}

/** The remembered closed tabs of this account, newest first. The same array comes back until the list changes. */
export function getClosedTabs(scope: BrowserStorageScope): readonly ClosedTab[] {
  return listFor(scope);
}

export function subscribeClosedTabs(listener: () => void): () => void {
  listenToOtherWindows();
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

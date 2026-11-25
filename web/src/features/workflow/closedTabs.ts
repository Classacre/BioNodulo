// Closing workflow tabs, and getting them back. Every closed tab that held a
// node is remembered (newest first, at most 20, for 30 days), per account like
// the recent workflows, so Reopen closed tab brings it back at its place with
// its camera, also after a reload. A cloud workflow is remembered by its row's
// id and opened again from the row; anything else by its content. Closing
// several tabs at once asks nothing when all of them are stored, and offers
// Undo instead.

import type { TFunction } from 'i18next';
import { toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { browserStorageKey, type BrowserStorageScope } from '../../utils/browserStorageScope';
import { workflowDocuments, type DocumentViewport } from './documents';
import type { OpenWorkflow } from './openWorkflow';
import { askBeforeClosing, needsAttention, type TabSaveState } from './saveState';

export const CLOSED_TABS_KEY = 'bionodulo.closedWorkflows.v1';
export const MAX_CLOSED_TABS = 20;
export const CLOSED_TAB_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;
/** How long the Undo of a batch close is offered. */
export const CLOSE_UNDO_MS = 10_000;
// The open tabs are stored in the same browser storage and come first: the
// remembered closed ones may take this much of it, the newest that fit.
const MAX_STORED_CHARS = 1_000_000;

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
  /** The content; absent for a cloud workflow, which is opened again from its row. */
  workflow?: Workflow;
}

function isClosedTab(value: unknown): value is ClosedTab {
  const entry = value as Partial<ClosedTab> | null;
  return Boolean(entry) && typeof entry!.key === 'string' && typeof entry!.id === 'string'
    && typeof entry!.name === 'string' && Number.isFinite(entry!.index) && Number.isFinite(entry!.closedAt)
    && (entry!.workflow === undefined || (typeof entry!.workflow === 'object' && Array.isArray(entry!.workflow?.nodes)));
}

// Per storage scope, newest first. Storage is read once per scope; what could
// not be stored (no account, storage full) is kept for this page.
const lists = new Map<string, ClosedTab[]>();
const listeners = new Set<() => void>();

function scopeId(scope: BrowserStorageScope): string {
  return scope.storageSuffix === null ? `memory:${scope.identity}` : scope.storageSuffix;
}

function readStored(key: string | null): ClosedTab[] {
  if (!key) return [];
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) || '[]');
    return Array.isArray(parsed) ? parsed.filter(isClosedTab) : [];
  } catch {
    return [];
  }
}

function fresh(entries: ClosedTab[], now: number): ClosedTab[] {
  return entries.filter(entry => now - entry.closedAt <= CLOSED_TAB_MAX_AGE_MS).slice(0, MAX_CLOSED_TABS);
}

function listFor(scope: BrowserStorageScope, now = Date.now()): ClosedTab[] {
  const id = scopeId(scope);
  let list = lists.get(id);
  if (!list) list = readStored(browserStorageKey(CLOSED_TABS_KEY, scope));
  const kept = fresh(list, now);
  lists.set(id, kept);
  return kept;
}

function store(scope: BrowserStorageScope, entries: ClosedTab[]): void {
  lists.set(scopeId(scope), entries);
  const key = browserStorageKey(CLOSED_TABS_KEY, scope);
  if (key) {
    let stored = entries;
    let text = JSON.stringify(stored);
    while (stored.length > 0 && text.length > MAX_STORED_CHARS) {
      stored = stored.slice(0, -1);
      text = JSON.stringify(stored);
    }
    try {
      localStorage.setItem(key, text);
    } catch {
      // Storage is full: they are kept for this page only.
    }
  }
  for (const listener of listeners) listener();
}

/** The remembered closed tabs of this account, newest first. */
export function getClosedTabs(scope: BrowserStorageScope): readonly ClosedTab[] {
  return listFor(scope);
}

export function subscribeClosedTabs(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Remembers tabs that were just closed; the newest first, so a batch is given in its tab order. */
export function rememberClosedTabs(entries: readonly ClosedTab[], scope: BrowserStorageScope): void {
  if (entries.length === 0) return;
  const keys = new Set(entries.map(entry => entry.key));
  const list = listFor(scope).filter(entry => !keys.has(entry.key));
  store(scope, fresh([...[...entries].sort((a, b) => b.closedAt - a.closedAt), ...list], Date.now()));
}

/** Takes entries off the list: they are being opened again. */
export function forgetClosedTabs(keys: readonly string[], scope: BrowserStorageScope): void {
  const taking = new Set(keys);
  const list = listFor(scope);
  if (!list.some(entry => taking.has(entry.key))) return;
  store(scope, list.filter(entry => !taking.has(entry.key)));
}

/**
 * Makes room for the open tabs, which share the browser's storage: the closed
 * tabs stay on this page but are no longer stored. True when that freed space.
 */
export function releaseClosedTabStorage(): boolean {
  let freed = false;
  try {
    for (let index = localStorage.length - 1; index >= 0; index -= 1) {
      const key = localStorage.key(index);
      if (key && (key === CLOSED_TABS_KEY || key.startsWith(`${CLOSED_TABS_KEY}.`))) {
        localStorage.removeItem(key);
        freed = true;
      }
    }
  } catch { /* nothing could be freed */ }
  return freed;
}

let entryCount = 0;
function entryKey(id: string, now: number): string {
  entryCount += 1;
  return `${id}:${now}:${entryCount}`;
}

/** What the editor lends closing and reopening. */
export interface TabCloseHost {
  /** The open tabs, in strip order, as last rendered. */
  workflows: readonly OpenWorkflow[];
  scope: BrowserStorageScope;
  t: TFunction;
  /** Whether the tab's work is stored now: read after a flush, not from the last render. */
  saveStateOf(id: string): TabSaveState;
  /** A cloud row exists for this tab, which reopening opens by its id. */
  isCloudRow(id: string): boolean;
  /** Saves a tab that cannot be stored where it lives: a copy for this computer, the cloud row, or a cloud copy. */
  save(wf: OpenWorkflow, state: TabSaveState): Promise<void>;
  /** Removes the tabs from the strip. */
  close(ids: readonly string[]): void;
  /** Opens remembered tabs again at their places. */
  reopen(entries: readonly ClosedTab[]): void | Promise<void>;
}

/**
 * Closes the tabs `ids`. A pending save is written first, so a tab that is
 * stored closes without a question; for those that are not, one question
 * names them all. A batch of several shows "Closed N tabs" with Undo.
 */
export async function closeWorkflowTabs(ids: readonly string[], host: TabCloseHost): Promise<void> {
  const closing = new Set(ids);
  const positions = new Map(host.workflows.map((wf, index) => [wf.id, index]));
  let tabs = host.workflows.filter(wf => closing.has(wf.id));
  if (tabs.length === 0) return;
  // What waits to be written (the local tabs, the camera) is written now, and
  // a cloud save that is on its way is finished before anything is asked.
  workflowDocuments.flush();
  const settling = tabs.filter(wf => {
    const state = host.saveStateOf(wf.id);
    return state !== 'saved' && !needsAttention(state);
  });
  if (settling.length) await Promise.allSettled(settling.map(wf => host.save(wf, host.saveStateOf(wf.id))));
  const asking = tabs.filter(wf => host.saveStateOf(wf.id) !== 'saved');
  if (asking.length) {
    const answer = await askBeforeClosing(
      asking.map(wf => ({ name: wf.name || host.t('common.untitled'), state: host.saveStateOf(wf.id) })), host.t,
    );
    if (answer === null) return;
    if (answer === 'save') {
      await Promise.allSettled(asking.map(wf => host.save(wf, host.saveStateOf(wf.id))));
      // A tab whose save did not go through stays open, with its message.
      const kept = new Set(asking.filter(wf => host.saveStateOf(wf.id) !== 'saved').map(wf => wf.id));
      tabs = tabs.filter(wf => !kept.has(wf.id));
    }
  }
  if (tabs.length === 0) return;
  const now = Date.now();
  const entries: ClosedTab[] = tabs.map(wf => ({
    key: entryKey(wf.id, now),
    id: wf.id,
    name: wf.name || host.t('common.untitled'),
    index: positions.get(wf.id) ?? 0,
    viewport: workflowDocuments.viewport(wf.id),
    closedAt: now,
    ...(host.isCloudRow(wf.id) ? {} : { workflow: wf }),
  }));
  // An empty tab is not worth reopening later; the Undo of this batch brings back every tab.
  rememberClosedTabs(entries.filter((_, index) => tabs[index].nodes.length > 0), host.scope);
  host.close(tabs.map(wf => wf.id));
  if (tabs.length < 2) return;
  toast.info(host.t('workflowTabs.closedMany', { count: tabs.length }), {
    id: `tabs-closed-${now}`,
    duration: CLOSE_UNDO_MS,
    actions: [{
      label: host.t('common.undo'),
      dismiss: true,
      onClick: () => {
        forgetClosedTabs(entries.map(entry => entry.key), host.scope);
        void host.reopen(entries);
      },
    }],
  });
}

// The open tabs of a desktop or self-hosted editor, kept in this browser so a
// reload brings them back. The hosted editor keeps its workflows in the cloud
// and never reads or writes this record.

import type { Workflow } from '../../types';
import { emptyWorkflow, normalizeWorkflow, withDistinctIds, type OpenWorkflow } from './openWorkflow';

export const LOCAL_WORKFLOWS_KEY = 'bionodulo.local.workflows';

/** Edits are written once they pause for this long, not on every change. */
export const LOCAL_SAVE_DELAY_MS = 500;

export interface LocalTabs {
  workflows: OpenWorkflow[];
  activeIndex: number;
  /** When the record was written (ms since the epoch), if it says. */
  savedAt?: number;
}

/** The workflows stored in this browser, in tab order; empty when there are none or the record is unreadable. */
export function readStoredLocalWorkflows(): LocalTabs {
  try {
    const raw = localStorage.getItem(LOCAL_WORKFLOWS_KEY);
    if (!raw) return { workflows: [], activeIndex: 0 };
    const parsed = JSON.parse(raw) as { workflows?: Workflow[]; activeIndex?: number; savedAt?: unknown };
    const workflows = Array.isArray(parsed.workflows)
      ? withDistinctIds(parsed.workflows.map(normalizeWorkflow).filter(wf => Array.isArray(wf.nodes) && Array.isArray(wf.edges)))
      : [];
    const savedAt = typeof parsed.savedAt === 'string' ? Date.parse(parsed.savedAt) : NaN;
    return {
      workflows,
      activeIndex: Math.max(0, Math.min(parsed.activeIndex ?? 0, workflows.length - 1)),
      savedAt: Number.isFinite(savedAt) ? savedAt : undefined,
    };
  } catch {
    return { workflows: [], activeIndex: 0 };
  }
}

/** The tabs to open: the stored ones, or one blank workflow. */
export function loadLocalWorkflows(): LocalTabs {
  const stored = readStoredLocalWorkflows();
  return stored.workflows.length ? stored : { workflows: [emptyWorkflow()], activeIndex: 0 };
}

/**
 * Stores the open tabs. Every write path into the tab state normalises, so
 * they are stored as they are. False when the browser refused the write
 * (private mode, quota).
 */
export function saveLocalWorkflows(workflows: readonly OpenWorkflow[], activeIndex: number): boolean {
  try {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
      version: 1,
      savedAt: new Date().toISOString(),
      activeIndex,
      workflows,
    }));
    return true;
  } catch {
    return false;
  }
}

/**
 * Writes the open tabs once edits pause, and at once when the page is hidden
 * or closed, so a burst of edits serialises every tab once instead of once per
 * change. Tabs that are the ones last written (or loaded) are not written again.
 */
export class LocalWorkflowWriter {
  private timer: ReturnType<typeof setTimeout> | null = null;
  private pending: LocalTabs | null = null;
  private stored: LocalTabs | null;
  private lastFailed = false;

  /**
   * `onWritten` hears the outcome of every write; `loaded` is what the record
   * already holds. `makeRoom` is asked once when the browser refuses a write:
   * it frees what else this editor keeps in the same storage and says whether
   * it did, and the write is then tried again.
   */
  constructor(
    private readonly onWritten: (ok: boolean) => void,
    loaded: LocalTabs | null = null,
    private readonly makeRoom: () => boolean = () => false,
  ) {
    this.stored = loaded;
  }

  get hasPending(): boolean {
    return this.pending !== null;
  }

  /** The tabs as the record holds them, as far as this writer knows: what it loaded or last wrote. */
  get written(): LocalTabs | null {
    return this.stored;
  }

  /** The last write was refused, and nothing has been written since. */
  get failed(): boolean {
    return this.lastFailed;
  }

  schedule(workflows: OpenWorkflow[], activeIndex: number): void {
    const current = this.pending ?? this.stored;
    if (current && current.workflows === workflows && current.activeIndex === activeIndex) return;
    this.pending = { workflows, activeIndex };
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = setTimeout(() => this.flush(), LOCAL_SAVE_DELAY_MS);
  }

  /** Writes what is waiting, now. */
  flush = (): void => {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    const pending = this.pending;
    if (!pending) return;
    this.pending = null;
    const ok = saveLocalWorkflows(pending.workflows, pending.activeIndex)
      || (this.makeRoom() && saveLocalWorkflows(pending.workflows, pending.activeIndex));
    if (ok) this.stored = pending;
    this.lastFailed = !ok;
    this.onWritten(ok);
  };

  /** Drops what is waiting without writing it: the tabs stopped being local ones. */
  cancel(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    this.pending = null;
  }

  /** Flushes when the page is hidden or goes away; returns the function that stops listening. */
  listen(): () => void {
    const onHidden = () => { if (document.visibilityState === 'hidden') this.flush(); };
    window.addEventListener('pagehide', this.flush);
    document.addEventListener('visibilitychange', onHidden);
    return () => {
      window.removeEventListener('pagehide', this.flush);
      document.removeEventListener('visibilitychange', onHidden);
    };
  }
}

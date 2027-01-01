// The open tabs of a desktop or self-hosted editor, kept in this browser so a
// reload brings them back. The hosted editor keeps its workflows in the cloud
// and never reads or writes this record.
//
// Several windows of the editor can have the record open at once. Each
// workflow in it carries the revision of its last write. A window writes a
// workflow only over the revision it read or wrote itself, keeps every
// workflow another window added or changed since, and removes only the
// workflows it closed whose revision is still its own. A workflow that
// another window changed since is not written over: the tab is told
// (`elsewhere`) and can load that version or keep its own as a copy. Other
// windows' writes are heard through the storage event. A record written
// before revisions existed reads as revision '' for each workflow, and the
// first write gives every workflow its revision.

import type { Workflow } from '../../types';
import { createWorkflowId } from '../../utils/workflowId';
import { foreignContent } from '../runs/foreignContent';
import { emptyWorkflow, normalizeWorkflow, withDistinctIds, workflowSaveKey, type OpenWorkflow } from './openWorkflow';

export const LOCAL_WORKFLOWS_KEY = 'bionodulo.local.workflows';

/** Edits are written once they pause for this long, not on every change. */
export const LOCAL_SAVE_DELAY_MS = 500;

export interface LocalTabs {
  workflows: OpenWorkflow[];
  activeIndex: number;
  /** When the record was written (ms since the epoch), if it says. */
  savedAt?: number;
  /** Per workflow id, the revision of its last write ('' when the record predates revisions). */
  revisions?: Readonly<Record<string, string>>;
}

/** The record as stored: other windows' workflows are written back exactly as they were read. */
interface StoredRecord {
  workflows: Workflow[];
  revisions: Record<string, string>;
  savedAt?: string;
}

/** A workflow as the record held it (null when it is new there), and what a write put in its place. */
export type Replaced = [stored: Workflow | null, now: OpenWorkflow];

function isStoredWorkflow(value: unknown): value is Workflow & { id: string } {
  const wf = value as Workflow | null;
  return Boolean(wf) && typeof wf === 'object' && typeof wf!.id === 'string' && Array.isArray(wf!.nodes) && Array.isArray(wf!.edges);
}

function parseRevisions(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === 'string'));
}

function readRecord(): StoredRecord | null {
  try {
    const raw = localStorage.getItem(LOCAL_WORKFLOWS_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { workflows?: unknown; revisions?: unknown; savedAt?: string };
    return {
      savedAt: parsed.savedAt,
      workflows: Array.isArray(parsed.workflows) ? parsed.workflows.filter(isStoredWorkflow) : [],
      revisions: parseRevisions(parsed.revisions),
    };
  } catch {
    return null;
  }
}

/** The workflows stored in this browser, in tab order; empty when there are none or the record is unreadable. */
export function readStoredLocalWorkflows(): LocalTabs {
  try {
    const raw = localStorage.getItem(LOCAL_WORKFLOWS_KEY);
    if (!raw) return { workflows: [], activeIndex: 0 };
    const parsed = JSON.parse(raw) as { workflows?: Workflow[]; activeIndex?: number; savedAt?: unknown; revisions?: unknown };
    const workflows = Array.isArray(parsed.workflows)
      ? withDistinctIds(parsed.workflows.map(normalizeWorkflow).filter(wf => Array.isArray(wf.nodes) && Array.isArray(wf.edges)))
      : [];
    const savedAt = typeof parsed.savedAt === 'string' ? Date.parse(parsed.savedAt) : NaN;
    return {
      workflows,
      activeIndex: Math.max(0, Math.min(parsed.activeIndex ?? 0, workflows.length - 1)),
      savedAt: Number.isFinite(savedAt) ? savedAt : undefined,
      revisions: parseRevisions(parsed.revisions),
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

/** What this window last read or wrote of one workflow: its revision then, and its content. */
interface Held {
  revision: string;
  key: string;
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
  private readonly writerId = createWorkflowId();
  private writes = 0;
  private readonly held = new Map<string, Held>();
  private behind: ReadonlySet<string> = new Set();
  // Tabs brought back from the recently closed ones: new in the record, and no new workflows.
  private readonly broughtBack = new Set<string>();
  private apart = false;
  // False once the tabs stopped being local ones (cancel), until the next schedule.
  private local = true;

  /**
   * `onWritten` hears the outcome of every write; `loaded` is what the record
   * already holds. `onElsewhere` hears which of this window's tabs another
   * window has stored a newer version of, whenever that changes. `onReplaced`
   * hears what a write put something else in the place of: each workflow as
   * the record held it and as it holds it now, and when it was last written.
   * Of a workflow that was made here since it hears too.
   */
  constructor(
    private readonly onWritten: (ok: boolean) => void,
    loaded: LocalTabs | null = null,
    private readonly onElsewhere: (ids: ReadonlySet<string>) => void = () => undefined,
    private readonly onReplaced?: (replaced: Replaced[], savedAt?: string) => void,
  ) {
    this.stored = loaded;
    // The blank tab of an editor without a record (no revisions then) is not stored yet: its first content begins a workflow.
    for (const wf of loaded?.revisions ? loaded.workflows : []) {
      this.held.set(wf.id, { revision: loaded!.revisions![wf.id] ?? '', key: workflowSaveKey(wf) });
    }
  }

  get hasPending(): boolean {
    return this.pending !== null;
  }

  /**
   * This window's tabs as the record holds them, as far as this writer knows:
   * what it loaded or last wrote, without the tabs another window has stored
   * a newer version of.
   */
  get written(): LocalTabs | null {
    if (!this.stored) return null;
    return { ...this.stored, workflows: this.stored.workflows.filter(wf => !this.behind.has(wf.id)) };
  }

  /** The last write was refused, and nothing has been written since. */
  get failed(): boolean {
    return this.lastFailed;
  }

  /** The tabs another window has stored a newer version of. */
  get elsewhere(): ReadonlySet<string> {
    return this.behind;
  }

  /** The content of tab `id` the record holds as this window holds it, if it does. */
  heldKey(id: string): string | undefined {
    return this.behind.has(id) ? undefined : this.held.get(id)?.key;
  }

  schedule(workflows: OpenWorkflow[], activeIndex: number, force = false): void {
    this.local = true;
    const current = this.pending ?? this.stored;
    if (!force && current && current.workflows === workflows && current.activeIndex === activeIndex) return;
    this.pending = { workflows, activeIndex };
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = setTimeout(() => this.flush(), this.apart ? 0 : LOCAL_SAVE_DELAY_MS);
    this.apart = false;
  }

  /** What was edited is written as it is, and the next change at once: the assistant's proposal is a write of its own. */
  setApart = (): void => {
    this.flush();
    this.apart = true;
  };

  /** These tabs were closed before and are open again. */
  broughtBackTabs(ids: Iterable<string>): void {
    for (const id of ids) this.broughtBack.add(id);
  }

  private nextRevision(): string {
    this.writes += 1;
    return `${this.writerId}.${this.writes}`;
  }

  private setBehind(ids: ReadonlySet<string>): void {
    const same = ids.size === this.behind.size && [...ids].every(id => this.behind.has(id));
    if (same) return;
    this.behind = ids;
    this.onElsewhere(ids);
  }

  /** Writes what is waiting, now. */
  flush = (): void => {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    const pending = this.pending;
    if (!pending) return;
    this.pending = null;
    const record = readRecord();
    const storedById = new Map((record?.workflows ?? []).map(wf => [wf.id!, wf]));
    const revisions: Record<string, string> = { ...record?.revisions };
    const held = new Map<string, Held>();
    const behind = new Set<string>();
    const mine: Workflow[] = [];
    const replaced: Replaced[] = [];
    for (const wf of pending.workflows) {
      const key = workflowSaveKey(wf);
      const before = this.held.get(wf.id);
      const stored = storedById.get(wf.id);
      const storedRevision = stored ? (record!.revisions[wf.id] ?? '') : undefined;
      if (!stored || storedRevision === before?.revision) {
        // Not in the record (new here, or closed in another window), or as
        // this window last left it.
        const revision = before && before.key === key ? before.revision : this.nextRevision();
        if (stored ? revision !== storedRevision : !before && !this.broughtBack.has(wf.id)) replaced.push([stored ?? null, wf]);
        mine.push(wf);
        revisions[wf.id] = revision;
        held.set(wf.id, { revision, key });
      } else if (workflowSaveKey(normalizeWorkflow(stored)) === key) {
        // Another window stored exactly what this one holds.
        mine.push(wf);
        held.set(wf.id, { revision: storedRevision!, key });
      } else {
        // Another window stored a newer version: it stays, and this tab is told.
        mine.push(stored);
        behind.add(wf.id);
        if (before) held.set(wf.id, before);
      }
    }
    const open = new Set(pending.workflows.map(wf => wf.id));
    const others = (record?.workflows ?? []).filter(wf => {
      if (open.has(wf.id!)) return false;
      const before = this.held.get(wf.id!);
      // Closed here, and nobody changed it since: it goes.
      if (before && before.revision === (record!.revisions[wf.id!] ?? '')) return false;
      return true;
    });
    const workflows = [...mine, ...others];
    const kept = new Set(workflows.map(wf => wf.id!));
    // The marks first: a window that hears of the new content finds them.
    const stores = pending.workflows.map(wf => wf.id).filter(id => !behind.has(id));
    foreignContent.storing(stores);
    let ok: boolean;
    try {
      localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
        version: 2,
        savedAt: new Date().toISOString(),
        activeIndex: pending.activeIndex,
        workflows,
        revisions: Object.fromEntries(Object.entries(revisions).filter(([id]) => kept.has(id))),
      }));
      ok = true;
    } catch {
      ok = false;
    }
    if (ok) {
      foreignContent.storedNow(stores);
      this.stored = pending;
      this.held.clear();
      for (const [id, value] of held) this.held.set(id, value);
      this.setBehind(behind);
      if (replaced.length > 0) this.onReplaced?.(replaced, record?.savedAt);
    }
    this.lastFailed = !ok;
    this.onWritten(ok);
  };

  /**
   * Another window changed the record: the tabs it stored a newer version of
   * are told, a version equal to this window's is taken as this window's, and
   * a tab it removed (closed there) is written again, since it is open here.
   */
  reconcile(): void {
    const current = this.pending ?? this.stored;
    if (!current || !this.local) return;
    const record = readRecord();
    const storedById = new Map((record?.workflows ?? []).map(wf => [wf.id!, wf]));
    const behind = new Set<string>();
    let missing = false;
    for (const wf of current.workflows) {
      const before = this.held.get(wf.id);
      if (!before) {
        // Not written from here yet: whatever was found at its last write still holds.
        if (this.behind.has(wf.id)) behind.add(wf.id);
        continue;
      }
      const stored = storedById.get(wf.id);
      if (!stored) {
        missing = true;
        continue;
      }
      const revision = record!.revisions[wf.id] ?? '';
      if (revision === before.revision) continue;
      const key = workflowSaveKey(wf);
      if (workflowSaveKey(normalizeWorkflow(stored)) === key) this.held.set(wf.id, { revision, key });
      else behind.add(wf.id);
    }
    this.setBehind(behind);
    if (missing) this.schedule(current.workflows, current.activeIndex, true);
  }

  /**
   * The version of tab `id` another window stored, which this window takes
   * from here on; null when the record no longer holds it.
   */
  takeElsewhere(id: string): OpenWorkflow | null {
    const record = readRecord();
    const stored = record?.workflows.find(wf => wf.id === id);
    if (!stored) {
      const behind = new Set(this.behind);
      behind.delete(id);
      this.setBehind(behind);
      const current = this.pending ?? this.stored;
      if (current) this.schedule(current.workflows, current.activeIndex, true);
      return null;
    }
    const wf = normalizeWorkflow(stored);
    this.held.set(id, { revision: record!.revisions[id] ?? '', key: workflowSaveKey(wf) });
    const behind = new Set(this.behind);
    behind.delete(id);
    this.setBehind(behind);
    return wf;
  }

  /** Drops what is waiting without writing it: the tabs stopped being local ones. */
  cancel(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    this.pending = null;
    this.local = false;
  }

  /**
   * Flushes when the page is hidden or goes away, and hears other windows'
   * writes; returns the function that stops listening.
   */
  listen(): () => void {
    const onHidden = () => { if (document.visibilityState === 'hidden') this.flush(); };
    const onStorage = (event: StorageEvent) => {
      if (event.key === LOCAL_WORKFLOWS_KEY || event.key === null) this.reconcile();
    };
    window.addEventListener('pagehide', this.flush);
    document.addEventListener('visibilitychange', onHidden);
    window.addEventListener('storage', onStorage);
    return () => {
      window.removeEventListener('pagehide', this.flush);
      document.removeEventListener('visibilitychange', onHidden);
      window.removeEventListener('storage', onStorage);
    };
  }
}

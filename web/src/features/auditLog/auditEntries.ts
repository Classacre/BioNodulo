// What an audit log says, whichever place it is kept in, and what the dialog
// makes of it: the saves of one sitting are one entry.

import type { AuditFlags } from './saveMarks';
import type { StepRef, ChangedStep, WorkflowChanges } from './workflowChanges';

export interface WorkflowAuditEntry {
  id: string;
  /** ISO time. */
  at: string;
  action: 'create' | 'update' | 'version_save' | 'version_restore' | 'version_delete' | 'run_submit' | 'run_cancel' | 'run_continue';
  /** The name of the account it was done with; null when that is not known. */
  person: string | null;
  /** This person's own account. */
  mine: boolean;
  /** The AI app it came from; null is the BioNodulo editor. */
  app: string | null;
  /** An AI did it. A person's own edit inside a chat window is theirs. */
  assistant: boolean;
  /** Null for a save older than this log, and for what changes no graph. */
  changes: WorkflowChanges | null;
  runId: string | null;
  /** What else there is to know: it may hold changes of others, BioNodulo brought the workflow up to date with it, a sample sheet did it. */
  notes: ReadonlyArray<Exclude<keyof AuditFlags, 'assistant'>>;
  /** A trigger of this computer started the run, and no person. */
  trigger?: true;
}

export interface WorkflowAudit {
  /** Newest first. */
  entries: WorkflowAuditEntry[];
  /** The `before` of the older entries; null at the end. */
  next: string | null;
}

/** An entry of the list: one of the log, several saves in a row, or a sample sheet. `at` is the last of them. */
export interface ShownEntry extends WorkflowAuditEntry {
  /** When the first of them was. */
  since: string;
  /** More than one of them moved steps, maybe the same ones: how many is not known. */
  movedAgain: boolean;
  /** Of a sample sheet: how many of its rows ran, 0 when it was only prepared; null while older ones may not have been read. */
  sheetRows?: number | null;
}

/** How long after the last save the next one still belongs to the same sitting. */
const SITTING_MS = 5 * 60_000;

const keyOf = ({ id, type }: StepRef) => JSON.stringify([type, id]);

/**
 * What several saves in a row, oldest first, changed as one. A step that came
 * and went again is not named. One that was taken out and came back is named as
 * both: a save does not say which settings it came back without. Links are only
 * counted in a save, so their numbers add up.
 */
export function together(saves: readonly WorkflowChanges[]): WorkflowChanges {
  const added = new Map<string, StepRef>();
  const removed = new Map<string, StepRef>();
  const changed = new Map<string, ChangedStep>();
  for (const save of saves) {
    for (const step of save.removed) if (!added.delete(keyOf(step))) removed.set(keyOf(step), step);
    for (const step of save.added) added.set(keyOf(step), step);
    for (const { params, renamed, state, ...step } of save.changed) {
      const key = keyOf(step);
      if (added.has(key)) {
        added.set(key, step);
        continue;
      }
      const known = changed.get(key);
      changed.set(key, {
        ...step,
        params: [...new Set([...known?.params ?? [], ...params])].sort(),
        ...((renamed || known?.renamed) && { renamed: true }),
        ...((state || known?.state) && { state: true }),
      });
    }
  }
  const sum = (count: (save: WorkflowChanges) => number) => saves.reduce((total, save) => total + count(save), 0);
  const more = sum(save => save.more ?? 0);
  return {
    added: [...added.values()],
    removed: [...removed.values()],
    changed: [...changed].filter(([key]) => !removed.has(key)).map(([, step]) => step),
    linksAdded: sum(save => save.linksAdded),
    linksRemoved: sum(save => save.linksRemoved),
    moved: Math.max(0, ...saves.map(save => save.moved)),
    ...(saves.some(save => save.renamed) && { renamed: true }),
    ...(saves.some(save => save.described) && { described: true }),
    ...(saves.some(save => save.other) && { other: true }),
    ...(more > 0 && { more }),
  };
}

/** What else is called a sheet stands for itself: no mark hides that a workflow was made or a run was cancelled. */
const isSheet = ({ notes, action }: WorkflowAuditEntry) => notes.includes('sheet') && (action === 'update' || action === 'run_submit');

function sameSitting(later: WorkflowAuditEntry, earlier: WorkflowAuditEntry): boolean {
  return later.person === earlier.person && later.mine === earlier.mine
    && later.app === earlier.app && later.assistant === earlier.assistant
    && isSheet(later) === isSheet(earlier)
    // A sheet saves and runs row by row.
    && (isSheet(later) || (later.action === 'update' && earlier.action === 'update'
      && (later.changes === null) === (earlier.changes === null)
      // What may be of others makes no entry of it that is this person's alone.
      && later.notes.includes('others') === earlier.notes.includes('others')))
    && Date.parse(later.at) - Date.parse(earlier.at) < SITTING_MS
    // The list stands by day.
    && new Date(later.at).toDateString() === new Date(earlier.at).toDateString();
}

/** The entries as the list shows them, newest first: the saves of one sitting as one, and a sample sheet. `whole`: there are no older ones. */
export function shownEntries(entries: readonly WorkflowAuditEntry[], whole: boolean): ShownEntry[] {
  const sittings: WorkflowAuditEntry[][] = [];
  for (const entry of entries) {
    const sitting = sittings[sittings.length - 1];
    if (sitting && sameSitting(sitting[sitting.length - 1], entry)) sitting.push(entry);
    else sittings.push([entry]);
  }
  return sittings.map((sitting, index) => {
    const first = sitting[sitting.length - 1];
    const changes = sitting.flatMap(entry => entry.changes ?? []).reverse();
    const shown: ShownEntry = {
      ...sitting[0],
      // Of the first: a save that joins the sitting leaves the entry in place.
      id: first.id,
      since: first.at,
      changes: changes.length > 1 ? together(changes) : changes[0] ?? null,
      movedAgain: changes.filter(change => change.moved > 0).length > 1,
      notes: [...new Set(sitting.flatMap(entry => entry.notes))],
    };
    if (!isSheet(first)) return shown;
    const runs = sitting.filter(entry => entry.action === 'run_submit');
    const sheetRows = whole || index < sittings.length - 1 ? runs.length : null;
    return {
      ...shown,
      sheetRows,
      runId: runs.flatMap(entry => entry.runId ?? []).join(' ') || null,
      ...(sheetRows !== 0 && {
        action: 'run_submit',
        // The rows of a sheet that ran were written into the workflow for their runs and taken out again: no
        // edits. An AI's are listed all the same: it can call anything a sheet.
        ...(!first.assistant && { changes: null }),
      }),
    };
  });
}

/** The log with a page of it that was just read: the older entries, or the newest ones once more. */
export function withPage(held: WorkflowAudit | null, page: WorkflowAudit, older: boolean): WorkflowAudit {
  if (!held) return page;
  if (older) return { entries: [...held.entries, ...page.entries], next: page.next };
  const read = new Set(page.entries.map(entry => entry.id));
  const rest = held.entries.filter(entry => !read.has(entry.id));
  // The page is the whole log, or more was done since than a page holds and what lies between is not known.
  if (page.next === null || rest.length === held.entries.length) return page;
  return { entries: [...page.entries, ...rest], next: held.next };
}

// An edit of a tab is made from the tab as it was last drawn. Changes can land
// on the tab after that and before the edit does (a collaborator's change the
// room handed over, a write that ended on a timer), so an edit is applied as
// what it changed, entry by entry, onto the tab as it is by then, instead of
// replacing it with lists that may lack those changes.

import type { Workflow, WorkflowEdge } from '../../types';

/** How the entries of a tab's list are told apart: by id, a link without one by its endpoints. */
function keyOfEntry(item: unknown): string {
  const entry = item as Partial<WorkflowEdge> | null;
  if (typeof entry?.id === 'string' && entry.id) return entry.id;
  const from = entry?.from;
  const to = entry?.to;
  return from && to ? `${from.node}:${from.output}->${to.node}:${to.input}` : '';
}

function sameEntry(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  try {
    return JSON.stringify(a) === JSON.stringify(b);
  } catch {
    return false;
  }
}

/**
 * `edited` was made from `base`; `now` is the list as it is by now. What the
 * edit added or changed is taken from it, what it removed is removed, and
 * every other entry is as it is in `now`: one changed since `base` keeps that
 * change, one added since `base` stays, one removed since `base` stays
 * removed. The order is the edit's, with entries added since after it.
 */
export function rebaseList<T>(edited: readonly T[], base: readonly T[], now: readonly T[]): T[] {
  if (now === base) return edited as T[];
  const before = new Map<string, T>();
  for (const item of base) before.set(keyOfEntry(item), item);
  const current = new Map<string, T>();
  for (const item of now) current.set(keyOfEntry(item), item);
  const out: T[] = [];
  const seen = new Set<string>();
  for (const item of edited) {
    const key = keyOfEntry(item);
    seen.add(key);
    const was = key ? before.get(key) : undefined;
    if (was === undefined || !sameEntry(was, item)) {
      out.push(item);
      continue;
    }
    const latest = current.get(key);
    if (latest !== undefined) out.push(latest);
  }
  for (const item of now) {
    const key = keyOfEntry(item);
    if (key && !seen.has(key) && !before.has(key)) out.push(item);
  }
  return out;
}

const LIST_FIELDS = ['nodes', 'edges', 'groups', 'comments'] as const;

/**
 * The part of `edit` (made from `base`) that changes `now`: its lists are
 * rebased entry by entry, its parameters and every other value it holds are
 * taken only where the edit changed them from `base`.
 */
export function rebaseEdit(edit: Partial<Workflow>, base: Workflow, now: Workflow): Partial<Workflow> {
  if (now === base) return edit;
  const out: Partial<Workflow> = {};
  for (const field of Object.keys(edit) as Array<keyof Workflow>) {
    const value = edit[field];
    const was = base[field];
    if ((LIST_FIELDS as readonly string[]).includes(field)) {
      if (value === was) continue;
      (out as Record<string, unknown>)[field] = rebaseList(
        (value ?? []) as unknown[], (was ?? []) as unknown[], (now[field] ?? []) as unknown[],
      );
      continue;
    }
    if (value === was || sameEntry(value, was)) continue;
    (out as Record<string, unknown>)[field] = value;
  }
  return out;
}

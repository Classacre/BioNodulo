// The open workflows that the editor's own assistant changed since they were
// last saved. The save that takes such a change along says so, and the audit
// log shows it as the assistant's.

let latest = 0;
const waiting = new Map<string, number>();

export const assistantWork = {
  /** The assistant's proposal was applied to this workflow. */
  note(id: string): void {
    waiting.set(id, latest += 1);
  },

  /** Its newest change that no save has taken along yet; undefined when there is none. */
  of: (id: string): number | undefined => waiting.get(id),

  /** A save with this change was accepted. One the assistant made while that save was on its way waits for the next. */
  saved(id: string, change: number | undefined): void {
    if (change !== undefined && waiting.get(id) === change) waiting.delete(id);
  },

  /** A draft got its row, and the row's id. */
  rename(from: string, to: string): void {
    const change = waiting.get(from);
    if (change === undefined) return;
    waiting.delete(from);
    waiting.set(to, change);
  },
};

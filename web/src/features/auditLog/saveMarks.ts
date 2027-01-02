// What the next save of an open workflow has to say of itself: that the
// editor's own assistant made what it takes along, or that others in a live
// session did some of it. The audit log shows it with the entry.

export type SaveMark = 'assistant' | 'others';
/** Each mark with the change it was last set for. */
export type SaveMarks = Readonly<Partial<Record<SaveMark, number>>>;

/**
 * What a request to the website says for the audit log; the website keeps it
 * with the record. `converted`: the editor brought an older document up to
 * date. `sheet`: a row of a sample sheet, or the workflow as it was before it.
 */
export type AuditFlags = Partial<Record<SaveMark | 'converted' | 'sheet', true>>;

let latest = 0;
const waiting = new Map<string, SaveMarks>();

const only = (marks: SaveMarks, kept: (mark: SaveMark, change: number) => boolean): SaveMarks => (
  Object.fromEntries(Object.entries(marks).filter(([mark, change]) => kept(mark as SaveMark, change))));

export const saveMarks = {
  /** This workflow holds something new of the assistant's, or of others. */
  note(id: string, mark: SaveMark): void {
    waiting.set(id, { ...waiting.get(id), [mark]: latest += 1 });
  },

  /** The marks no save has taken along yet. */
  of: (id: string): SaveMarks => waiting.get(id) ?? {},

  /** Those of `marks` that no save has taken along since they were read. */
  left: (id: string, marks: SaveMarks): SaveMarks => only(marks, (mark, change) => waiting.get(id)?.[mark] === change),

  /** A save with these marks was accepted. What was noted while it was on its way waits for the next one. */
  saved(id: string, marks: SaveMarks): void {
    waiting.set(id, only(saveMarks.of(id), (mark, change) => marks[mark] !== change));
  },

  /** A draft got its row, and the row's id. */
  rename(from: string, to: string): void {
    waiting.set(to, saveMarks.of(from));
    waiting.delete(from);
  },
};

/** The `audit` of a request; undefined when there is nothing to say. */
export function auditFlags(marks: SaveMarks, more: { converted?: boolean; sheet?: boolean } = {}): AuditFlags | undefined {
  const names = Object.entries({ ...marks, ...more }).filter(([, set]) => set).map(([name]) => [name, true]);
  return names.length > 0 ? Object.fromEntries(names) as AuditFlags : undefined;
}

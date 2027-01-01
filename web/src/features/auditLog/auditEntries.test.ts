import { describe, expect, it } from 'vitest';
import { shownEntries, together, withPage, type WorkflowAuditEntry } from './auditEntries';
import { isEmpty, type ChangedStep, type StepRef, type WorkflowChanges } from './workflowChanges';

const NONE: WorkflowChanges = { added: [], removed: [], changed: [], linksAdded: 0, linksRemoved: 0, moved: 0 };
const save = (changes: Partial<WorkflowChanges>): WorkflowChanges => ({ ...NONE, ...changes });
const step = (id: string, title?: string): StepRef => ({ id, type: 'fastqc', ...(title ? { title } : {}) });
const set = (id: string, params: string[], more: Partial<ChangedStep> = {}): ChangedStep => ({ ...step(id), params, ...more });

describe('several saves as one', () => {
  it('do not name a step that came and went again', () => {
    const changes = together([
      save({ added: [step('a'), step('b')], linksAdded: 1 }), save({ changed: [set('a', ['threads'])] }), save({ removed: [step('a')], linksRemoved: 1 }),
    ]);
    expect(changes).toEqual(save({ added: [step('b')], linksAdded: 1, linksRemoved: 1 }));
    expect(isEmpty(together([save({ added: [step('a')] }), save({ removed: [step('a')] })]))).toBe(true);
  });

  it('do not name a step that was taken out and came back, but what was set on it before', () => {
    const changes = together([save({ changed: [set('a', ['threads'])] }), save({ removed: [step('a')] }), save({ added: [step('a')] })]);
    expect(changes).toEqual(save({ changed: [set('a', ['threads'])] }));
  });

  it('call a new step by its last title and do not list its settings', () => {
    expect(together([save({ added: [step('a')] }), save({ changed: [set('a', ['threads'], { title: 'Reads', renamed: true })] })]))
      .toEqual(save({ added: [step('a', 'Reads')] }));
  });

  it('name each setting of a step once, and nothing more of a step that is gone in the end', () => {
    expect(together([
      save({ changed: [set('a', ['threads', 'kmer']), set('b', ['x'])] }), save({ changed: [set('a', ['adapter', 'threads'], { state: true })] }),
      save({ removed: [step('b')] }),
    ])).toEqual(save({ changed: [set('a', ['adapter', 'kmer', 'threads'], { state: true })], removed: [step('b')] }));
  });

  it('take a step of another type under the same id for another step', () => {
    const other = { id: 'a', type: 'multiqc' };
    expect(together([save({ added: [step('a')] }), save({ removed: [step('a')], added: [other] })])).toEqual(save({ added: [other] }));
  });

  it('keep every mark, and count what lists left out', () => {
    expect(together([save({ renamed: true, more: 2, moved: 3 }), save({ described: true, more: 1, moved: 1 }), save({ other: true })]))
      .toEqual(save({ renamed: true, described: true, other: true, more: 3, moved: 3 }));
  });
});

const NOON = Date.parse('2026-12-31T12:00:00');
const entry = (id: string, minutes: number, more: Partial<WorkflowAuditEntry> = {}): WorkflowAuditEntry => ({
  id, at: new Date(NOON + minutes * 60_000).toISOString(), action: 'update', person: 'Mika', mine: true, app: null, assistant: false,
  changes: save({ moved: 1 }), runId: null, ...more,
});
const ids = (entries: WorkflowAuditEntry[]) => shownEntries(entries).map(shown => shown.id);

describe('the entries of the list', () => {
  it('are one for the saves of a sitting, each less than five minutes after the one before', () => {
    const shown = shownEntries([
      entry('d', 20, { changes: save({ added: [step('late')] }) }), entry('c', 8, { changes: save({ removed: [step('a')], moved: 1 }) }),
      entry('b', 4, { changes: save({ added: [step('b')], moved: 2 }) }), entry('a', 0, { changes: save({ added: [step('a')] }) }),
    ]);
    expect(shown.map(({ id, since, at }) => [id, since, at])).toEqual([
      ['d', entry('', 20).at, entry('', 20).at], ['a', entry('', 0).at, entry('', 8).at]]);
    expect(shown[1].changes).toEqual(save({ added: [step('b')], moved: 2 }));
    expect(shown.map(({ movedAgain }) => movedAgain)).toEqual([false, true]);
    // Five minutes are too long.
    expect(ids([entry('b', 5), entry('a', 0)])).toEqual(['b', 'a']);
  });

  it('stay apart by person, app, AI, what was done, and whether it is known', () => {
    for (const other of [
      { person: 'Ada', mine: false }, { mine: false }, { app: 'ChatGPT' }, { assistant: true }, { action: 'version_save' as const }, { changes: null },
    ]) expect(ids([entry('b', 1, other), entry('a', 0)])).toEqual(['b', 'a']);
    expect(ids([entry('c', 2), entry('b', 1, { assistant: true }), entry('a', 0)])).toEqual(['c', 'b', 'a']);
    // Two runs are two runs.
    expect(ids([entry('b', 1, { action: 'run_submit' }), entry('a', 0, { action: 'run_submit' })])).toEqual(['b', 'a']);
    expect(shownEntries([entry('b', 1, { changes: null }), entry('a', 0, { changes: null })])).toMatchObject([{ id: 'a', changes: null }]);
  });

  it('end with the day', () => {
    expect(ids([entry('b', 12 * 60 + 1), entry('a', 12 * 60 - 1)])).toEqual(['b', 'a']);
  });
});

describe('a page that was read', () => {
  const page = (names: string, next: string | null = null) => ({ entries: [...names].map(name => entry(name, 0)), next });
  const read = (...args: Parameters<typeof withPage>) => {
    const { entries, next } = withPage(...args);
    return [entries.map(item => item.id).join(''), next];
  };

  it('of older entries goes behind the others', () => {
    expect(read(page('fe', 'e'), page('dc', 'c'), true)).toEqual(['fedc', 'c']);
  });

  it('of the newest ones goes before those that were read already', () => {
    expect(read(page('fedc', 'c'), page('gf', 'f'), false)).toEqual(['gfedc', 'c']);
    // The whole log is on the page.
    expect(read(page('b', 'b'), page('dc'), false)).toEqual(['dc', null]);
    // More was done meanwhile than a page holds.
    expect(read(page('fedc', 'c'), page('zy', 'y'), false)).toEqual(['zy', 'y']);
    expect(read(null, page('a', 'a'), false)).toEqual(['a', 'a']);
  });
});

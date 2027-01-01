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

  it('name a step that was taken out and came back as both: it may have come back without its settings', () => {
    const changes = together([save({ changed: [set('a', ['threads'])] }), save({ removed: [step('a')] }), save({ added: [step('a', 'Again')] })]);
    expect(changes).toEqual(save({ added: [step('a', 'Again')], removed: [step('a')] }));
    // Gone in the end, and nothing else.
    expect(together([save({ removed: [step('a')] }), save({ added: [step('a')] }), save({ removed: [step('a')] })]))
      .toEqual(save({ removed: [step('a')] }));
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
  changes: save({ moved: 1 }), runId: null, notes: [], ...more,
});
const ids = (entries: WorkflowAuditEntry[]) => shownEntries(entries, true).map(shown => shown.id);

describe('the entries of the list', () => {
  it('are one for the saves of a sitting, each less than five minutes after the one before', () => {
    const shown = shownEntries([
      entry('d', 20, { changes: save({ added: [step('late')] }) }), entry('c', 8, { changes: save({ removed: [step('a')], moved: 1 }) }),
      entry('b', 4, { changes: save({ added: [step('b')], moved: 2 }) }), entry('a', 0, { changes: save({ added: [step('a')] }) }),
    ], true);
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
    expect(shownEntries([entry('b', 1, { changes: null }), entry('a', 0, { changes: null })], true)).toMatchObject([{ id: 'a', changes: null }]);
  });

  it('keep what may be of others apart from what is this person\'s alone, and every other note', () => {
    expect(ids([entry('b', 1, { notes: ['others'] }), entry('a', 0)])).toEqual(['b', 'a']);
    expect(shownEntries([entry('b', 1, { notes: ['converted'] }), entry('a', 0)], true)).toMatchObject([{ id: 'a', notes: ['converted'] }]);
  });

  it('are one for a sample sheet, its saves and its runs, with the number of its rows', () => {
    const edit = (id: string, minutes: number) => entry(id, minutes, { notes: ['sheet'], changes: save({ changed: [set('reads', ['file'])], renamed: true }) });
    const run = (id: string, minutes: number) => entry(id, minutes, { action: 'run_submit', changes: null, notes: ['sheet'], runId: `run-${id}` });
    const sheet = [edit('back', 5), run('d', 4), edit('c', 3), run('b', 2), edit('a', 1)];
    const shown = shownEntries([entry('later', 6), ...sheet, entry('before', 0)], true);
    expect(shown.map(({ id }) => id)).toEqual(['later', 'a', 'before']);
    expect(shown[1]).toMatchObject({ since: sheet[4].at, at: sheet[0].at, changes: null, sheetRows: 2, runId: 'run-d run-b' });
    // While older entries are not read, some of its rows may be among them.
    expect(shownEntries(sheet, false)).toMatchObject([{ sheetRows: null }]);
    expect(shownEntries([...sheet, entry('before', 0)], false)[0]).toMatchObject({ sheetRows: 2 });
    // Another run is another run.
    expect(ids([entry('own', 2, { action: 'run_submit', changes: null }), run('a', 1)])).toEqual(['own', 'a']);
  });

  it('do not call a sheet of which no run started one that ran, and say what its saves changed', () => {
    const edit = (id: string, minutes: number, params: string[]) => entry(id, minutes, { notes: ['sheet'], changes: save({ changed: [set('reads', params)] }) });
    const saves = [edit('b', 2, ['file']), edit('a', 1, ['sample'])];
    const [shown] = shownEntries(saves, true);
    expect(shown).toMatchObject({ id: 'a', action: 'update', sheetRows: 0, runId: null, changes: save({ changed: [set('reads', ['file', 'sample'])] }) });
    expect(shownEntries([...saves, entry('before', 0)], false)[0]).toMatchObject({ sheetRows: 0 });
    // While older entries are not read, its runs may be among them.
    expect(shownEntries(saves, false)).toMatchObject([{ action: 'run_submit', sheetRows: null, changes: null }]);
  });

  it('list what an AI changed whatever it calls a sheet', () => {
    const ai = { assistant: true, app: 'AI app', notes: ['sheet' as const] };
    const sheet = [
      entry('b', 2, { ...ai, action: 'run_submit', changes: null, runId: 'run-1' }), entry('a', 1, { ...ai, changes: save({ removed: [step('qc')] }) }),
    ];
    for (const whole of [true, false]) {
      expect(shownEntries(sheet, whole)).toMatchObject([{ action: 'run_submit', sheetRows: whole ? 1 : null, changes: save({ removed: [step('qc')] }) }]);
    }
  });

  it('take nothing for part of a sheet but its saves and its runs', () => {
    const marked = (id: string, minutes: number, more: Partial<WorkflowAuditEntry>) => entry(id, minutes, { notes: ['sheet'], changes: null, ...more });
    const shown = shownEntries([
      marked('stop', 3, { action: 'run_cancel', runId: 'run-1' }), marked('run', 2, { action: 'run_submit', runId: 'run-1' }), marked('made', 1, { action: 'create' }),
    ], true);
    expect(shown.map(({ action, sheetRows }) => [action, sheetRows])).toEqual([['run_cancel', undefined], ['run_submit', 1], ['create', undefined]]);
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

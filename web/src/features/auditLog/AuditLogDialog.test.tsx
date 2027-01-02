// The audit log dialog: what an entry says, who did it, and how the list is
// read. Where it is kept is a stand-in here (auditStores.test.tsx).
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../../i18n';
import { applyPalette, BUILT_IN_PALETTES, getActivePaletteId } from '../../state/palettes';
import { installTestCommands, type TestCommands } from '../../test/helpers/commands';
import { paintedText, STATES, type State } from '../../test/helpers/paintedText';
import type { ObjectInfo, Workflow } from '../../types';
import AuditLogDialog from './AuditLogDialog';
import type { WorkflowAudit, WorkflowAuditEntry } from './auditEntries';
import type { AuditOf, ReadAudit } from './auditStores';
import type { StepRef, WorkflowChanges } from './workflowChanges';

const place = vi.hoisted(() => ({
  of: null as unknown,
  locate: vi.fn<(at: unknown) => Promise<boolean>>(),
  saved: vi.fn<(text: string, name: string, mime: string) => void>(),
}));
vi.mock('./auditStores', () => ({ auditOf: () => place.of }));
vi.mock('../issues/locateNode', () => ({ locateNode: place.locate }));
vi.mock('../../utils', async importOriginal => ({ ...(await importOriginal<object>()), saveToFile: place.saved }));
vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

const OBJECT_INFO = {
  fastqc: { id: 'fastqc', display_name: 'FastQC' },
  trimmomatic: { id: 'trimmomatic', display_name: 'Trimmomatic' },
  bwa_mem: {
    id: 'bwa_mem', display_name: 'BWA-MEM',
    input_types: { required: { threads: { type: 'INT' } }, optional: { k: { type: 'INT', label: 'K-mer size' } } },
  },
} as unknown as ObjectInfo;
const workflow = {
  id: 'wf', name: 'Mine', edges: [], nodes: [{ id: 'qc', type: 'fastqc', position: [0, 0], params: {} }, { id: 'align', type: 'bwa_mem', position: [0, 0], params: {} }],
} as unknown as Workflow;

const NOW = new Date(2026, 11, 31, 15, 0);
const at = (hour: number, minute = 0, day = 31) => new Date(2026, 11, day, hour, minute).toISOString();
const step = (id: string, type: string, title?: string): StepRef => ({ id, type, ...(title ? { title } : {}) });
const changes = (more: Partial<WorkflowChanges>): WorkflowChanges => ({ added: [], removed: [], changed: [], linksAdded: 0, linksRemoved: 0, moved: 0, ...more });
let count = 0;
const entry = (more: Partial<WorkflowAuditEntry> = {}): WorkflowAuditEntry => ({
  id: `e${count += 1}`, at: at(10), action: 'update', person: 'Mika', mine: true, app: null, assistant: false, changes: null, runId: null, notes: [], ...more,
});

const read = vi.fn<ReadAudit>();
const onClose = vi.fn();
let commands: TestCommands;
const open = async (entries: WorkflowAuditEntry[] = [], next: string | null = null) => {
  read.mockResolvedValue({ entries, next });
  const view = render(<AuditLogDialog workflow={workflow} objectInfo={OBJECT_INFO} onClose={onClose} />);
  await act(async () => undefined);
  return view;
};
const rows = () => [...document.querySelectorAll<HTMLElement>('.audit-entry')];
const lines = (row: HTMLElement) => [...row.querySelectorAll('p')].map(line => line.textContent);
const press = (name: string | RegExp) => act(async () => { fireEvent.click(screen.getByRole('button', { name })); });

beforeEach(async () => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date', 'setInterval', 'clearInterval'] });
  await setLanguage('en');
  read.mockReset();
  onClose.mockReset();
  place.of = { read } satisfies AuditOf;
  place.locate.mockReset().mockResolvedValue(true);
  place.saved.mockReset();
  commands = installTestCommands();
});
afterEach(() => {
  commands.dispose();
  vi.useRealTimers();
});

describe('an entry', () => {
  it('says in plain words what was done, with the names the canvas shows', async () => {
    await open([
      entry({ at: at(14), changes: changes({ added: [step('qc', 'fastqc'), step('gone', 'trimmomatic')], linksAdded: 3, moved: 4 }) }),
      entry({ at: at(13), changes: changes({ changed: [{ ...step('align', 'bwa_mem'), params: ['k', 'threads'] }], linksRemoved: 1 }) }),
      entry({ at: at(12), changes: changes({
        changed: [{ ...step('qc', 'fastqc', 'Before trimming'), params: [], renamed: true, state: true }],
        removed: [step('f', 'group'), step('x', 'their_own_node')], moved: 1, renamed: true, described: true, other: true, more: 2,
      }) }),
      entry({ at: at(11), action: 'run_submit', runId: 'r' }), entry({ at: at(10), action: 'version_restore' }),
      entry({ at: at(9) }), entry({ at: at(8), action: 'create' }),
    ]);
    // Of a long entry the first lines, and the rest on request.
    expect(lines(rows()[2])).toEqual(['Removed Frame and their_own_node', 'Renamed FastQC to Before trimming', 'Changed whether Before trimming runs', 'and 5 more changes']);
    await press('and 5 more changes');
    expect(rows().map(lines)).toEqual([
      ['Added FastQC and Trimmomatic', 'Connected 3 links', 'Moved 4 steps'],
      ['Changed K-mer size and Threads of BWA-MEM', 'Removed 1 link'],
      [
        'Removed Frame and their_own_node', 'Renamed FastQC to Before trimming', 'Changed whether Before trimming runs', 'Moved 1 step',
        'Renamed the workflow', 'Changed the description of the workflow',
        'Changed something else, such as comments, workflow parameters or the look of a step', '2 more steps are not listed',
      ],
      ['Started a run'], ['Restored a version'], ['Saved without details'], ['Created the workflow'],
    ]);
  });

  it('says what else there is to know of it, below its lines and never behind "more"', async () => {
    const edits = changes({ added: [step('qc', 'fastqc')], linksAdded: 1, linksRemoved: 1, moved: 1, renamed: true });
    await open([
      entry({ at: at(14), notes: ['others', 'converted'], changes: edits }),
      entry({ at: at(13), changes: changes({ changed: [
        { ...step('in', 'input_file'), params: [], renamed: true }, { ...step('align', 'bwa_mem'), params: [], renamed: true },
      ] }) }),
    ]);
    expect(rows().map(lines)).toEqual([
      ['Added FastQC', 'Connected 1 link', 'Removed 1 link', 'and 2 more changes',
        'BioNodulo also brought this older workflow up to date.', 'In a shared session: may hold changes of others too.'],
      // The log does not hold a title that is the name of a file: it may have got one.
      ['Changed the title of input_file', 'Took away the title of BWA-MEM'],
    ]);
  });

  it('is one line for a sample sheet, in which no row stands as an edit', async () => {
    const sheet = [3, 2, 1].flatMap(row => [
      entry({ at: at(14, row, 31), action: 'run_submit', runId: `run-${row}`, notes: ['sheet'] }),
      entry({ at: at(14, row, 31), notes: ['sheet'], changes: changes({ renamed: true }) }),
    ]);
    const view = await open(sheet);
    expect(rows().map(lines)).toEqual([['Ran a sample sheet (3 rows)']]);
    await press('Export CSV');
    expect(place.saved.mock.calls[0][0].split('\r\n')[1]).toBe(`"${at(14, 3)}","Mika","","","Ran a sample sheet (3 rows)","run-3 run-2 run-1"`);
    view.unmount();
    await open(sheet, at(14, 1));
    expect(rows().map(lines)).toEqual([['Ran a sample sheet. Its first rows are among the older entries.']]);
  });

  it('says of a sample sheet of which no run started what was prepared, and of an AI\'s also what it changed', async () => {
    const notes = ['sheet' as const];
    const edited = changes({ added: [step('qc', 'fastqc')] });
    const ai = { assistant: true, app: 'AI app', notes };
    const list = [
      entry({ at: at(14, 9), ...ai, action: 'run_submit', runId: 'run-1' }), entry({ at: at(14, 8), ...ai, changes: edited }),
      entry({ at: at(14, 2), notes, changes: changes({ renamed: true }) }), entry({ at: at(14, 1), notes, changes: null }),
    ];
    const view = await open(list);
    expect(rows().map(lines)).toEqual([
      ['Ran a sample sheet (1 row)', 'Added FastQC'], ['Prepared a sample sheet; no run started', 'Renamed the workflow']]);
    view.unmount();
    await setLanguage('es');
    await open(list.slice(3));
    expect(rows().map(lines)).toEqual([['Preparó una hoja de muestras; no se inició ninguna ejecución']]);
  });

  it('cuts a long list of names and opens the rest', async () => {
    await open([entry({ changes: changes({ added: ['A', 'B', 'C', 'D', 'E', 'F'].map(name => step(name, 'fastqc', name)) }) })]);
    expect(lines(rows()[0])).toEqual(['Added A, B, C, and 3 more']);
    await press('3 more');
    expect(lines(rows()[0])).toEqual(['Added A, B, C, D, E, and F']);
    // The button is gone; the keyboard goes on from the entry.
    expect(rows()[0]).toHaveFocus();
  });

  it('leads to a step that is still in the workflow, and only to such a one', async () => {
    await open([entry({ changes: changes({ added: [step('qc', 'fastqc'), step('gone', 'trimmomatic'), step('align', 'fastqc', 'Another step then')] }) })]);
    expect(within(rows()[0]).getAllByRole('button')).toHaveLength(1);
    await press('FastQC');
    expect(place.locate).toHaveBeenCalledExactlyOnceWith({ nodeId: 'qc' });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('stands by day with its time, and is one for the saves of a sitting', async () => {
    await open([
      entry({ at: at(14, 6), changes: changes({ moved: 1 }) }), entry({ at: at(14, 2), changes: changes({ moved: 2 }) }),
      entry({ at: at(9, 0, 30) }), entry({ at: at(9, 0, 3) }),
    ]);
    expect(screen.getAllByRole('heading', { level: 3 }).map(day => day.textContent)).toEqual(['Today', 'Yesterday', 'Thursday, December 3']);
    expect(within(screen.getByRole('region', { name: 'Today' })).getAllByRole('listitem')).toHaveLength(1);
    expect(rows()[0].querySelector('time')?.textContent).toMatch(/^2:02\sPM – 2:06\sPM$/);
    // The same step may have been moved twice.
    expect(lines(rows()[0])).toEqual(['Moved steps']);
    expect(rows()[1].querySelector('time')?.textContent).toMatch(/^9:00\sAM$/);
  });
});

describe('who did it', () => {
  const who = () => rows().map(row => row.querySelector('.audit-who')!.textContent!.replace(/\d+:\d+\s[AP]M$/, ''));

  it('is told apart by a mark with words when it was an AI, with the person it acted for', async () => {
    await open([
      entry({ at: at(14), app: 'ChatGPT', assistant: true }), entry({ at: at(13), app: 'Claude Code', assistant: true, person: null }),
      entry({ at: at(12), assistant: true }), entry({ at: at(11), app: 'AI app', assistant: true, person: null, mine: false }),
      entry({ at: at(10), app: 'ChatGPT' }), entry({ at: at(9) }), entry({ at: at(8), person: null }), entry({ at: at(7), person: null, mine: false }),
      entry({ at: at(6), notes: ['others'] }), entry({ at: at(5), person: null, mine: false, action: 'run_submit', trigger: true }),
    ]);
    expect(who()).toEqual([
      'AI: ChatGPTfor Mika', 'AI: Claude Codefor you', 'AI assistantfor Mika', 'AI: AI app',
      'Mikain ChatGPT', 'Mika', 'You', 'Somebody else', 'Mika and others', 'A trigger',
    ]);
    expect(rows().map(row => row.dataset.assistant)).toEqual(['true', 'true', 'true', 'true', ...Array(6).fill(undefined)]);
    expect(rows().map(row => row.querySelector('.audit-ai svg') !== null)).toEqual([true, true, true, true, ...Array(6).fill(false)]);
  });

  it('is said in Spanish too', async () => {
    await setLanguage('es');
    await open([entry({ app: 'Claude', assistant: true, changes: changes({ added: [step('qc', 'fastqc'), step('gone', 'trimmomatic')], linksAdded: 1 }) })]);
    expect(who()[0]).toMatch(/^IA: Claudepara Mika/);
    expect(lines(rows()[0])).toEqual(['Añadió FastQC y Trimmomatic', 'Conectó 1 enlace']);
  });

  it('reads at 4.5:1 in every theme, the mark and the tinted row as well', async () => {
    const start = getActivePaletteId();
    await open([
      entry({ at: at(14), assistant: true, app: 'ChatGPT', changes: changes({ added: [step('qc', 'fastqc'), step('gone', 'trimmomatic')] }) }),
      entry({ at: at(9), app: 'Claude', notes: ['others'], changes: changes({ added: [step('qc', 'fastqc')] }) }),
    ]);
    const surface = document.querySelector<HTMLElement>('.audit-sheet')!;
    surface.style.background = 'var(--surface)';
    const texts = [...surface.querySelectorAll('.audit-ai, .audit-for, .audit-person, .audit-who > time, .audit-entry > p, .audit-step, .audit-entry strong, .audit-choice > .btn')];
    expect(texts.length).toBeGreaterThan(9);
    const faint: string[] = [];
    for (const { id } of BUILT_IN_PALETTES) {
      applyPalette(id);
      for (const text of texts) {
        for (const state of Object.keys(STATES) as State[]) {
          const seen = paintedText(text, state);
          if (seen.ratio < 4.5) faint.push(`${id} ${text.className} ${state}: ${seen.text} on ${seen.ground}, ${seen.ratio.toFixed(2)}`);
        }
      }
    }
    applyPalette(start);
    expect(faint).toEqual([]);
  }, 30_000);
});

describe('the list', () => {
  it('shows only what an AI did when asked, and all again', async () => {
    await open([entry()]);
    expect(read).toHaveBeenLastCalledWith({ before: undefined, assistant: false });
    expect(screen.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true');
    read.mockResolvedValue({ entries: [], next: null });
    await press('AI only');
    expect(read).toHaveBeenLastCalledWith({ before: undefined, assistant: true });
    expect(screen.getByRole('button', { name: 'AI only' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('No change by an AI is listed.')).toBeInTheDocument();
    await press('All');
    expect(read).toHaveBeenLastCalledWith({ before: undefined, assistant: false });
    expect(screen.getByText('Every change from now on is listed here.')).toBeInTheDocument();
  });

  it('is read again while it is on screen, and keeps the older entries that were asked for', async () => {
    const [first, second, third] = [entry({ at: at(12), action: 'version_save' }), entry({ at: at(11), action: 'run_submit' }), entry({ at: at(13), action: 'version_delete' })];
    await open([first], first.at);
    read.mockResolvedValue({ entries: [second], next: null });
    await press('Show older');
    expect(read).toHaveBeenLastCalledWith({ before: first.at, assistant: false });
    expect(rows().map(lines)).toEqual([['Saved a version'], ['Started a run']]);
    expect(screen.queryByRole('button', { name: 'Show older' })).toBeNull();

    read.mockResolvedValue({ entries: [third, first], next: first.at });
    await act(async () => { vi.advanceTimersByTime(10_000); });
    expect(rows().map(lines)).toEqual([['Deleted a version'], ['Saved a version'], ['Started a run']]);

    // Not while nobody sees it.
    read.mockClear();
    const hidden = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    await act(async () => { vi.advanceTimersByTime(60_000); });
    expect(read).not.toHaveBeenCalled();
    hidden.mockRestore();
  });

  it('says that it cannot be loaded, keeps what it has, and tries again', async () => {
    read.mockRejectedValueOnce(new Error('internal detail'));
    render(<AuditLogDialog workflow={workflow} objectInfo={OBJECT_INFO} onClose={onClose} />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading the audit log...');
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('The audit log could not be loaded.'));
    expect(screen.queryByText(/internal detail/)).toBeNull();
    read.mockResolvedValue({ entries: [entry()], next: null });
    await press('Retry');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(rows()).toHaveLength(1);
    read.mockRejectedValueOnce(new Error('gone'));
    await act(async () => { vi.advanceTimersByTime(10_000); });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(rows()).toHaveLength(1);
  });

  it('counts only the newest answer', async () => {
    let late!: (page: WorkflowAudit) => void;
    read.mockReturnValueOnce(new Promise(resolve => { late = resolve; }));
    render(<AuditLogDialog workflow={workflow} objectInfo={OBJECT_INFO} onClose={onClose} />);
    read.mockResolvedValue({ entries: [entry({ assistant: true })], next: null });
    await press('AI only');
    await act(async () => late({ entries: [entry(), entry({ at: at(5) })], next: null }));
    expect(rows()).toHaveLength(1);
  });

  it('says why there is none', async () => {
    for (const [why, text] of [
      ['unsaved', /not saved in your account yet/], ['guest', /belongs to the team/], ['ended', /on the computer of its host/],
    ] as const) {
      place.of = { read: null, why } satisfies AuditOf;
      const view = await open();
      expect(screen.getByText(text)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'All' })).toBeNull();
      view.unmount();
    }
    expect(read).not.toHaveBeenCalled();
  });

  it('leads to Versions', async () => {
    await open([entry()]);
    await press('Compare or go back');
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('versions');
  });

  it('goes into a CSV as it is listed, where a title is never a formula', async () => {
    await open([
      entry({ at: at(14), app: 'ChatGPT', assistant: true, changes: changes({ added: [step('a', 'fastqc', '=HYPERLINK("http://x")')], linksAdded: 2 }) }),
      entry({ at: at(9), action: 'run_submit', runId: 'run-1', person: '=1+1' }),
    ]);
    await press('Export CSV');
    const [text, name, mime] = place.saved.mock.calls[0];
    expect([name, mime]).toEqual(['audit-wf.csv', 'text/csv']);
    expect(text.split('\r\n')).toEqual([
      '"Time","Person","App","AI","What was done","Run"',
      `"${at(14)}","Mika","ChatGPT","ChatGPT","Added =HYPERLINK(""http://x""); Connected 2 links",""`,
      `"${at(9)}","'=1+1","","","Started a run","run-1"`,
    ]);
  });
});

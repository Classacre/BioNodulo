// Runs that left the engine's memory: the Runs panel reads them from the run
// store page by page, and by id when one is asked for. The engine here answers
// like bionodulo/api/routes/runs.py: summaries sorted by creation time, while
// the editor's list holds the runs that finished last.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import BottomConsole from '../components/layout/BottomConsole';
import RunsDrawer, { type RunsDrawerHandlers } from '../components/layout/RunsDrawer';
import { createClearHistoryHandler, createDeleteHistoryEntryHandler, createRetryRunHandler } from '../features/runs/runActions';
import { readOlderRuns } from '../features/runs/olderRuns';
import { clearRunDetailCache, openRunIdAtom, showRunInPanel, showRunLog } from '../features/runs/runDetail';
import { storedLogStatesAtom } from '../features/runs/runLogs';
import { setLanguage } from '../i18n';
import { setLogs, storedLogRunsAtom } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { canvasRunAtom, canvasRunScopeAtom, getRuns, olderRunsAtom, runsAtom, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn(), apiGetText: vi.fn(async () => ''), apiPost: vi.fn(), apiDelete: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...await importOriginal<typeof import('../api/client')>(), ...mocks }));
vi.mock('../state/dialogs', async importOriginal => ({ ...await importOriginal<typeof import('../state/dialogs')>(), confirmDialog: async () => true }));

interface StoredRun { run_id: string; status: string; created: number; finished: number; workflow_id?: string }

const store = getDefaultStore();
const T0 = Date.UTC(2026, 9, 1) / 1000;
const id = (index: number) => `r${String(index).padStart(4, '0')}`;

let stored: StoredRun[] = [];
/** Answers wait here while a test holds them. */
let held: Array<() => void> | null = null;
let pageError: Error | null = null;
let recordError: Error | null = null;

/** Run `index` of the store: created and finished `index` minutes after the first one. */
function storedRun(index: number, patch: Partial<StoredRun> = {}): StoredRun {
  return { run_id: id(index), status: 'completed', created: T0 + index * 60, finished: T0 + index * 60 + 1, workflow_id: 'wf', ...patch };
}
const storeOf = (count: number) => Array.from({ length: count }, (_, index) => storedRun(index));

function summary(run: StoredRun) {
  return {
    run_id: run.run_id, status: run.status, workflow_id: run.workflow_id ?? null, workflow_name: `Calc ${run.run_id}`,
    created_at: run.created, started_at: run.created, finished_at: run.finished, client_session_id: null,
  };
}

function answerPage(query: URLSearchParams) {
  const wanted = query.get('status')!.split(',');
  const limit = Number(query.get('limit'));
  const offset = Number(query.get('offset'));
  if (!(limit >= 1 && limit <= 500) || !(offset >= 0)) throw new ApiError('bad page', 422, 'Unprocessable', null);
  const rows = stored.filter(run => wanted.includes(run.status))
    .sort((a, b) => b.created - a.created || (a.run_id < b.run_id ? 1 : -1));
  return { runs: rows.slice(offset, offset + limit).map(summary), offset, limit, has_more: rows.length > offset + limit };
}

function answerRecord(runId: string) {
  if (recordError) throw recordError;
  const run = stored.find(candidate => candidate.run_id === runId);
  if (!run) throw new ApiError('not found', 404, 'Not Found', null);
  return {
    ...summary(run), execution_plan: ['trim', 'align', 'sort'], node_statuses: [],
    previews: { trim: `C:\\runs\\${runId}\\trim\\report.html` }, artifacts: { trim: `C:\\runs\\${runId}\\trim\\report.html` },
    run_dir: `C:\\runs\\${runId}`,
    workflow: { nodes: [{ id: 'align', type: 'bwa_mem', ui: { title: 'Align reads' } }] },
    result: { metadata: { nodes: {
      trim: { type: 'fastp', status: 'completed' },
      align: { type: 'bwa_mem', status: run.status === 'failed' ? 'failed' : 'completed', ...(run.status === 'failed' ? { error: 'index not found' } : {}) },
    } } },
  };
}

/** The records the editor holds of these stored runs, the last to finish first, as GET /api/history gives them. */
function asListed(runs: StoredRun[]): RunRecord[] {
  return [...runs].sort((a, b) => b.finished - a.finished).map(run => ({
    run_id: run.run_id, workflow_id: run.workflow_id, workflow_name: `Calc ${run.run_id}`,
    status: run.status === 'failed' ? 'error' : run.status as RunRecord['status'],
    node_statuses: [], node_outputs: {}, execution_plan: ['trim'], previews: {}, artifacts: {},
    start_time: new Date(run.created * 1000).toISOString(), end_time: new Date(run.finished * 1000).toISOString(),
  }));
}
/** What the engine still holds in memory: the runs that finished last. */
const inMemory = (count = 100) => asListed(stored).slice(0, count);

const paths = () => mocks.apiGet.mock.calls.map(([path]) => path as string);
const pageRequests = () => paths().filter(path => path.startsWith('/api/runs?'));
const recordRequests = (runId: string) => paths().filter(path => path === `/api/runs/${runId}`);
const listedIds = () => [...document.querySelectorAll('.run-row-toggle')].map(row => row.getAttribute('title')!);
// By class, and a click without the role queries: they walk a list of hundreds of rows for seconds.
const showButton = () => document.querySelector<HTMLButtonElement>('.runs-older button');
const message = () => document.querySelector<HTMLElement>('.runs-older [role="status"]');
const row = (runId: string) => document.querySelector<HTMLElement>(`.run-row-toggle[title="${runId}"]`)!;
const searchField = () => document.querySelector<HTMLInputElement>('.runs-drawer-search')!;
const card = (runId: string) => row(runId).closest<HTMLElement>('.run-row')!;
/** Lets every answer that is not held arrive. */
const settle = () => act(async () => { for (let turn = 0; turn < 20; turn += 1) await Promise.resolve(); });
const release = async () => { const answers = held ?? []; held = null; answers.forEach(answer => answer()); await settle(); };
const press = async () => { expect(showButton()).toHaveTextContent('Show older runs'); fireEvent.click(showButton()!); await settle(); };
/**
 * What the panel said about a run that is not, or no longer, in the list. By
 * the sentences themselves: a toast of another test's run can still be on
 * screen (one that lands after its own test cleared them).
 */
const RUN_NOTICES = [
  'This run is no longer stored.',
  'This run was started in the cloud. Open the cloud editor from the website: its History panel lists the latest ones.',
  'This run is not in the list on this computer. If it was started in the cloud, open the cloud editor from the website: its History panel lists the latest ones.',
  'That run is no longer stored; it has been taken off the list',
  'That run was already gone; it has been taken off the list',
];
const said = () => getNotificationsSnapshot().map(item => String(item.title)).filter(title => RUN_NOTICES.includes(title));

function changeLists(update: (previous: RunRecord[]) => RunRecord[]) {
  setRuns(update);
  store.set(olderRunsAtom, update);
}
const deleteHere = async (runId: string) => {
  const handler = createDeleteHistoryEntryHandler({ setRuns: changeLists });
  await act(async () => { await handler({ run_id: runId } as RunRecord); });
};
const clearHere = async () => { await act(async () => { await createClearHistoryHandler({ setRuns: changeLists })(); }); };

const drawer = (handlers: RunsDrawerHandlers = {}, open = true) => <RunsDrawer open={open} onClose={vi.fn()} olderRuns {...handlers} />;
async function openPanel(handlers: RunsDrawerHandlers = {}) {
  const view = render(drawer(handlers));
  await settle();
  return view;
}
/** Presses until the button is gone. */
async function pressToTheEnd() {
  for (let turn = 0; turn < 20 && showButton(); turn += 1) await press();
  expect(showButton()).toBeNull();
}
function expectEveryStoredRunOnce() {
  const ids = listedIds();
  expect(new Set(ids).size).toBe(ids.length);
  expect([...ids].sort()).toEqual(expect.arrayContaining(stored.map(run => run.run_id).sort()));
}

beforeEach(async () => {
  await setLanguage('en');
  held = null;
  pageError = null;
  recordError = null;
  mocks.apiGet.mockReset().mockImplementation(async (path: string) => {
    const url = new URL(path, 'http://engine');
    const reply = () => {
      if (url.pathname === '/api/runs') {
        if (pageError) throw pageError;
        return answerPage(url.searchParams);
      }
      if (url.pathname.endsWith('/logs')) return { finished_at: 'x', logs: [{ node_id: 'align', stream: 'stdout', message: 'index not found', timestamp: '2026-10-01T00:00:00Z' }] };
      return answerRecord(url.pathname.split('/').pop()!);
    };
    // The engine reads its store when it is asked, not when the answer arrives.
    const answer = reply();
    if (held) await new Promise<void>(resolve => held!.push(resolve));
    return answer;
  });
  mocks.apiDelete.mockReset().mockImplementation(async (path: string) => {
    const runId = path.split('/').pop();
    // As the engine answers (DELETE /api/history/{run_id}): a run it does not have is 404.
    if (!stored.some(run => run.run_id === runId)) throw new ApiError('not found', 404, 'Not Found', null);
    stored = stored.filter(run => run.run_id !== runId);
  });
  mocks.apiPost.mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/history/clear') stored = [];
    return { run_id: 'again' };
  });
  clearRunDetailCache();
  dismissAllNotifications();
  store.set(openRunIdAtom, null);
  store.set(olderRunsAtom, []);
  store.set(storedLogStatesAtom, new Map());
  store.set(storedLogRunsAtom, []);
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  setLogs([]);
  stored = storeOf(250);
  setRuns(inMemory());
});
afterEach(() => { cleanup(); setRuns([]); store.set(olderRunsAtom, []); setLogs([]); });

describe('paging older runs', () => {
  it('adds the next hundred at each press, in date order, until every stored run is listed', async () => {
    await openPanel();
    const before = listedIds();
    expect(before).toHaveLength(100);
    await press();
    expect(listedIds()).toEqual(Array.from({ length: 200 }, (_, index) => id(249 - index)));
    expect(listedIds().slice(0, 100)).toEqual(before);
    expect(message()).toHaveTextContent('100 older runs added.');
    await press();
    expect(listedIds()).toEqual(Array.from({ length: 250 }, (_, index) => id(249 - index)));
    expect(showButton()).toBeNull();
    expect(message()).toHaveTextContent('50 older runs added. Every stored run is listed.');
  });

  it('finds the runs created after some that finished later', async () => {
    // Three runs took days: they are among the last to finish, and runs 150 to 152 are not in memory in their place.
    for (const index of [50, 51, 52]) stored[index] = storedRun(index, { finished: T0 + 1_000_000 + index });
    setRuns(inMemory());
    const missing = [id(152), id(151), id(150)];
    expect(getRuns().filter(run => missing.includes(run.run_id))).toEqual([]);
    await openPanel();
    await press();
    expect(listedIds().slice(0, 3)).toEqual([id(52), id(51), id(50)]);
    expect(listedIds().slice(100, 103)).toEqual(missing);
    await pressToTheEnd();
    expectEveryStoredRunOnce();
  });

  it('neither repeats nor skips a run when one finishes and one is deleted here between two presses', async () => {
    await openPanel();
    await press();
    const finished = storedRun(300);
    stored.push(finished);
    await act(async () => { setRuns(previous => [...asListed([finished]), ...previous]); });
    await deleteHere(id(200));
    await pressToTheEnd();
    expectEveryStoredRunOnce();
    expect(listedIds()).not.toContain(id(200));
  });

  it('finds every stored run after listed ones were deleted in another window', async () => {
    await openPanel();
    await press();
    stored = stored.filter(run => run.run_id < id(200) || run.run_id >= id(210));
    await pressToTheEnd();
    expectEveryStoredRunOnce();
  });

  it('does not bring back a run that was deleted here while a page was on its way', async () => {
    await openPanel();
    held = [];
    fireEvent.click(showButton()!);
    await deleteHere(id(240));
    await release();
    expect(listedIds()).toHaveLength(199);
    expect(listedIds()).not.toContain(id(240));
  });

  it('shows each run once when the history arrives after a page', async () => {
    setRuns([]);
    await openPanel();
    await press();
    expect(listedIds()).toHaveLength(100);
    await act(async () => { setRuns(inMemory()); });
    await settle();
    expect(listedIds()).toEqual(Array.from({ length: 100 }, (_, index) => id(249 - index)));
    await press();
    expect(listedIds()).toHaveLength(200);
    await pressToTheEnd();
    expectEveryStoredRunOnce();
  });

  it('reads on past the longest page when more runs are listed than it holds', async () => {
    stored = storeOf(1300);
    setRuns(inMemory(1100));
    // Without the panel: it would draw 1,300 rows.
    const seen = new Set<string>();
    await expect(readOlderRuns(seen)).resolves.toEqual({ added: 100, more: true });
    await expect(readOlderRuns(seen)).resolves.toEqual({ added: 100, more: false });
    expect(new Set([...getRuns(), ...store.get(olderRunsAtom)].map(run => run.run_id)).size).toBe(1300);
    expect(pageRequests().every(path => Number(new URLSearchParams(path.split('?')[1]).get('limit')) <= 500)).toBe(true);
  });

  it('adds nothing when the history is cleared while a page is on its way', async () => {
    await openPanel();
    held = [];
    fireEvent.click(showButton()!);
    await clearHere();
    await release();
    expect(listedIds()).toEqual([]);
    expect(showButton()).toBeNull();
    expect(message()).toBeNull();
  });

  it('does not take the only listed run, deleted while a page was on its way, for a cleared history', async () => {
    setRuns(inMemory(1));
    await openPanel();
    held = [];
    fireEvent.click(showButton()!);
    await deleteHere(id(249));
    await release();

    expect(listedIds()).not.toEqual([]);
    expect(message()).toHaveTextContent('older runs added.');
  });

  it('leaves the list as it was when a page fails, says so, and tries again with the same button', async () => {
    await openPanel();
    const before = listedIds();
    pageError = new ApiError('down', 500, 'Error', null);
    await press();
    expect(listedIds()).toEqual(before);
    expect(document.querySelector('.runs-older [role="alert"]')).toHaveTextContent('Older runs could not be read. Try again.');
    pageError = null;
    await press();
    expect(document.querySelector('[role="alert"]')).toBeNull();
    expect(listedIds()).toHaveLength(200);
  });

  it('keeps the focus on the button while it loads, and moves it to the message when the button goes', async () => {
    stored = storeOf(150);
    setRuns(inMemory());
    await openPanel();
    const button = showButton()!;
    button.focus();
    held = [];
    fireEvent.click(button);
    expect(button).toHaveTextContent('Loading older runs…');
    expect(button).toHaveAttribute('aria-busy', 'true');
    expect(button).toHaveFocus();
    const asked = pageRequests().length;
    fireEvent.click(button);
    expect(pageRequests()).toHaveLength(asked);
    await release();
    expect(button).not.toBeInTheDocument();
    expect(message()).toHaveFocus();
  });

  it('does not change what the canvas paints, also when an older run is of the open workflow', async () => {
    stored = storeOf(250).map((run, index) => ({ ...run, workflow_id: index < 150 ? 'open' : 'wf' }));
    setRuns(inMemory());
    store.set(canvasRunScopeAtom, {
      workflow: { id: 'open', nodes: [], edges: [] } as unknown as Workflow, editorMode: false, cloudSources: new Map(),
    });
    const before = store.get(runsAtom);
    expect(store.get(canvasRunAtom)).toBeNull();
    await openPanel();
    await press();
    expect(listedIds()).toHaveLength(200);
    expect(store.get(runsAtom)).toBe(before);
    expect(store.get(canvasRunAtom)).toBeNull();
  });
});

describe('whether there are older runs', () => {
  it('offers nothing when every stored run is listed', async () => {
    stored = storeOf(100);
    setRuns(inMemory());
    await openPanel();
    expect(pageRequests()).toHaveLength(1);
    expect(showButton()).toBeNull();
  });

  it('offers nothing when the panel was open before the history had been read', async () => {
    stored = storeOf(100);
    setRuns([]);
    held = [];
    await openPanel();
    await act(async () => { setRuns(inMemory()); });
    await release();
    expect(showButton()).toBeNull();
  });

  it('asks nothing where the engine has no run store (the hosted editor)', async () => {
    await openPanel({ olderRuns: false });
    act(() => showRunInPanel('elsewhere'));
    await settle();
    expect(mocks.apiGet).not.toHaveBeenCalled();
    expect(showButton()).toBeNull();
  });

  it('says what a filter and a search cover, also when nothing matches', async () => {
    const note = 'Filter and search cover only the runs listed so far.';
    await openPanel();
    expect(screen.queryByText(note)).toBeNull();
    fireEvent.change(searchField(), { target: { value: id(200) } });
    expect(screen.getByText(note)).toBeInTheDocument();
    fireEvent.change(searchField(), { target: { value: 'nothing like it' } });
    expect(screen.getByText('No runs match the current filter.')).toBeInTheDocument();
    expect(screen.getByText(note)).toBeInTheDocument();
    fireEvent.change(searchField(), { target: { value: '' } });
    fireEvent.click(document.querySelector('.run-filter.is-failed')!);
    expect(screen.getByText(note)).toBeInTheDocument();
  });
});

describe('an older run', () => {
  const OLD = id(120);
  beforeEach(() => { stored[120] = storedRun(120, { status: 'failed' }); });

  it('reads its record once when it is opened, and shows its steps, outputs and folder', async () => {
    await openPanel();
    await press();
    expect(card(OLD)).not.toHaveTextContent('No node plan');
    held = [];
    fireEvent.click(row(OLD));
    expect(card(OLD)).toHaveTextContent('Loading this run…');
    expect(card(OLD)).not.toHaveTextContent('This run has no node plan.');
    await release();
    const steps = within(card(OLD)).getByRole('list', { name: 'Nodes in execution order' });
    expect([...steps.querySelectorAll('.run-detail-node-title')].map(title => title.getAttribute('title'))).toEqual(['trim', 'align', 'sort']);
    expect(steps).toHaveTextContent('Align reads');
    expect(steps).toHaveTextContent('index not found');
    expect([...card(OLD).querySelectorAll('.run-detail-chip')].map(chip => chip.textContent)).toEqual(['report.html']);
    expect(within(card(OLD)).getByTitle(`C:\\runs\\${OLD}`)).toBeInTheDocument();
    expect(recordRequests(OLD)).toHaveLength(1);
    expect(card(OLD)).not.toHaveTextContent('No node plan');
  });

  it('leaves the list when it is deleted, and with all others when the history is cleared', async () => {
    await openPanel();
    await press();
    await deleteHere(OLD);
    expect(listedIds()).toHaveLength(199);
    expect(listedIds()).not.toContain(OLD);
    await clearHere();
    await settle();
    expect(listedIds()).toEqual([]);
    expect(showButton()).toBeNull();
  });

  it('gives the run that repeats it its steps', async () => {
    const onRetryRun = createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn() });
    await openPanel({ onRetryRun });
    await press();
    fireEvent.click(within(card(OLD)).getByRole('button', { name: 'Retry' }));
    await settle();
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith(`/api/runs/${OLD}/retry`);
    expect(getRuns().find(run => run.run_id === 'again')?.execution_plan).toEqual(['trim', 'align', 'sort']);
  });

  it('is in the console once its log was asked for, and the other older runs are not', async () => {
    mocks.apiGet.mockClear();
    store.set(olderRunsAtom, asListed([stored[120], stored[119]]).map(run => ({ ...run, execution_plan: [] })));
    render(<BottomConsole onClose={vi.fn()} />);
    await settle();
    expect(recordRequests(OLD)).toHaveLength(0);
    act(() => showRunLog(OLD, 'align'));
    await waitFor(() => expect(document.querySelector(`[data-run-id="${OLD}"]`)).toHaveTextContent(`Calc ${OLD}`));
    await settle();
    expect(recordRequests(OLD)).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Report' }));
    await settle();
    const options = screen.getAllByRole<HTMLOptionElement>('option').map(option => option.value);
    expect(options).toContain(OLD);
    expect(options).not.toContain(id(119));
  });
});

describe('Show in History for a run that is not listed', () => {
  const opened = (runId: string) => document.querySelector(`[aria-expanded="true"][aria-controls="run-detail-${runId}"]`);

  it('lists the stored run at its place and opens it, and the paging still finds the others', async () => {
    await openPanel();
    fireEvent.change(searchField(), { target: { value: 'nothing like it' } });
    act(() => showRunInPanel(id(20)));
    await settle();
    expect(opened(id(20))).not.toBeNull();
    expect(searchField().value).toBe('');
    expect(listedIds()).toEqual([...Array.from({ length: 100 }, (_, index) => id(249 - index)), id(20)]);
    await pressToTheEnd();
    expectEveryStoredRunOnce();
  });

  it('says once that a run is no longer stored', async () => {
    const view = await openPanel();
    act(() => showRunInPanel('deleted-long-ago'));
    await settle();
    const said = () => getNotificationsSnapshot().filter(item => item.title === 'This run is no longer stored.');
    expect(said()).toHaveLength(1);
    dismissAllNotifications();
    view.rerender(drawer({}, false));
    view.rerender(drawer());
    await settle();
    expect(said()).toHaveLength(0);
    expect(recordRequests('deleted-long-ago')).toHaveLength(1);
  });

  it('does not ask again for a run that was shown and then deleted', async () => {
    await openPanel();
    act(() => showRunInPanel(id(200)));
    await settle();
    const asked = recordRequests(id(200)).length;
    await deleteHere(id(200));
    await settle();
    expect(recordRequests(id(200))).toHaveLength(asked);
    expect(getNotificationsSnapshot()).toHaveLength(0);
  });

  it('takes a run another window deleted off the list when its record is read', async () => {
    await openPanel();
    await press();
    const gone = id(100);
    stored = stored.filter(entry => entry.run_id !== gone);

    await act(async () => { fireEvent.click(row(gone)); });
    await settle();

    expect(said()).toEqual(['That run is no longer stored; it has been taken off the list']);
    expect(listedIds()).not.toContain(gone);
  });

  it('takes a run another window deleted off the list when the delete is refused', async () => {
    await openPanel();
    await press();
    const gone = id(100);
    stored = stored.filter(entry => entry.run_id !== gone);

    await deleteHere(gone);

    expect(said()).toEqual(['That run was already gone; it has been taken off the list']);
    expect(listedIds()).not.toContain(gone);
  });

  it('does not say that a cloud run is gone, and does not ask the engine for it', async () => {
    await openPanel();
    act(() => showRunInPanel('cloud-run', 'cloud'));
    await settle();

    expect(said()).toEqual(['This run was started in the cloud. Open the cloud editor from the website: its History panel lists the latest ones.']);
    expect(recordRequests('cloud-run')).toEqual([]);
  });

  it('claims nothing for a run whose kind is not known', async () => {
    await openPanel();
    act(() => showRunInPanel('from-an-older-chat', 'unknown'));
    await settle();

    expect(said()).toEqual([
      'This run is not in the list on this computer. If it was started in the cloud, open the cloud editor from the website: its History panel lists the latest ones.',
    ]);
    expect(recordRequests('from-an-older-chat')).toHaveLength(1);
  });

  it('clears no filter later when the run could not be read', async () => {
    await openPanel();
    fireEvent.change(searchField(), { target: { value: 'nothing like it' } });
    recordError = new ApiError('down', 500, 'Error', null);
    act(() => showRunInPanel(id(100)));
    await settle();
    expect(searchField().value).toBe('nothing like it');

    recordError = null;
    await press();

    expect(store.get(olderRunsAtom).map(entry => entry.run_id)).toContain(id(100));
    expect(searchField().value).toBe('nothing like it');
  });
});
